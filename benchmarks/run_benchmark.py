"""Measure event-ingestion latency and asynchronous webhook delivery.

Example:
  python benchmarks/run_benchmark.py --base-url http://localhost:8000 \
    --username benchuser \
    --receiver-url https://YOUR-NGROK-DOMAIN.ngrok-free.app/flaky \
    --requests 100 --concurrency 5 --mode flaky

The receiver URL must be publicly reachable because the app rejects private,
loopback and link-local webhook destinations (SSRF protection).
"""
import argparse
import getpass
import json
import secrets
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import UTC, datetime

import requests


def percentile(values, p):
    if not values:
        return None
    ordered = sorted(values)
    index = (len(ordered) - 1) * p / 100
    low = int(index)
    high = min(low + 1, len(ordered) - 1)
    return ordered[low] + (ordered[high] - ordered[low]) * (index - low)


def report_latency(label, values):
    if not values:
        print(f"{label}: no successful samples")
        return
    print(
        f"{label}: n={len(values)} p50={percentile(values, 50):.2f}ms "
        f"p95={percentile(values, 95):.2f}ms p99={percentile(values, 99):.2f}ms "
        f"max={max(values):.2f}ms"
    )


def get_token(base, username, password):
    response = requests.post(
        f"{base}/api/token/",
        json={"username": username, "password": password},
        timeout=15,
    )
    response.raise_for_status()
    return response.json()["access"]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--username", required=True)
    parser.add_argument("--receiver-url", required=True)
    parser.add_argument("--requests", type=int, default=100)
    parser.add_argument("--concurrency", type=int, default=5)
    parser.add_argument("--event-type", default="payment.success")
    parser.add_argument("--mode", choices=["ok", "fail", "flaky", "slow"], default="ok")
    parser.add_argument("--delivery-timeout", type=int, default=180)
    args = parser.parse_args()
    if args.requests < 1 or args.concurrency < 1:
        parser.error("--requests and --concurrency must be positive")
    if args.delivery_timeout < 1:
        parser.error("--delivery-timeout must be positive")

    base = args.base_url.rstrip("/")
    session = requests.Session()
    password = getpass.getpass("Benchmark account password: ")
    token = get_token(base, args.username, password)
    headers = {"Authorization": f"Bearer {token}"}
    run_id = uuid.uuid4().hex[:12]

    # Create a dedicated webhook for this run.
    hook = session.post(
        f"{base}/api/webhooks/",
        headers=headers,
        json={
            "url": args.receiver_url,
            "event_type": args.event_type,
            "secret": secrets.token_urlsafe(32),
            "is_active": True,
        },
        timeout=20,
    )
    hook.raise_for_status()
    webhook_id = hook.json()["id"]
    print(f"Run ID: {run_id} | webhook_id={webhook_id} | mode={args.mode}")

    def publish(i):
        sent_ms = time.time_ns() / 1_000_000
        body = {
            "event_type": args.event_type,
            "payload": {
                "benchmark_id": run_id,
                "sequence": i,
                "sent_at_epoch_ms": sent_ms,
                "created_at_utc": datetime.now(UTC).isoformat(),
                "data": {"amount": 1000 + i, "currency": "INR"},
            },
        }
        started = time.perf_counter()
        try:
            response = requests.post(
                f"{base}/api/events/", headers=headers, json=body, timeout=30
            )
            elapsed_ms = (time.perf_counter() - started) * 1000
            payload = response.json()
            event_id = payload.get("event_id") if response.ok and isinstance(payload, dict) else None
            return {
                "status": response.status_code,
                "latency_ms": elapsed_ms,
                "event_id": event_id,
                "error": response.text[:250] if not response.ok else ("Successful response did not contain event_id" if event_id is None else None),
            }
        except requests.RequestException as exc:
            return {"status": "exception", "latency_ms": None, "event_id": None, "error": str(exc)}

    wall_start = time.perf_counter()
    results = []
    with ThreadPoolExecutor(max_workers=args.concurrency) as pool:
        futures = [pool.submit(publish, i) for i in range(args.requests)]
        for future in as_completed(futures):
            results.append(future.result())
    publish_wall_s = time.perf_counter() - wall_start
    success = [r for r in results if r["status"] == 201 and r["event_id"] is not None]
    failed = [r for r in results if not (r["status"] == 201 and r["event_id"] is not None)]
    api_latencies = [r["latency_ms"] for r in success if r["latency_ms"] is not None]
    print(f"\nINGESTION: accepted={len(success)}/{args.requests} rejected_or_error={len(failed)}")
    print(f"Ingestion throughput: {len(success) / publish_wall_s:.2f} accepted events/sec; wall={publish_wall_s:.2f}s")
    report_latency("API publish latency", api_latencies)
    if failed:
        print("First errors:", json.dumps(failed[:5], indent=2))

    event_ids = {r["event_id"] for r in success if r["event_id"] is not None}
    if not event_ids:
        print("No events accepted; delivery phase skipped.")
        return

    # Poll only this webhook's delivery rows; stop when each accepted event
    # has succeeded, exhausted 4 attempts, or received a non-retryable 4xx.
    deadline = time.monotonic() + args.delivery_timeout
    final_rows = {}
    done = False
    while time.monotonic() < deadline:
        page_url = f"{base}/api/deliveries/?webhook={webhook_id}"
        while page_url:
            response = session.get(page_url, headers=headers, timeout=20)
            response.raise_for_status()
            data = response.json()
            rows = data if isinstance(data, list) else data.get("results", [])
            for row in rows:
                if row.get("event") in event_ids:
                    final_rows[row["event"]] = row
            page_url = data.get("next") if isinstance(data, dict) else None
        done = True
        for event_id in event_ids:
            row = final_rows.get(event_id)
            if row is None:
                done = False
                break
            code = row.get("response_code")
            terminal_4xx = isinstance(code, int) and 400 <= code < 500 and code not in (408, 429)
            if row.get("status") != "success" and row.get("attempt_count", 0) < 4 and not terminal_4xx:
                done = False
                break
        if done:
            break
        time.sleep(1)

    completion = "COMPLETE" if done else "INCOMPLETE - polling timed out; observed rows only"
    print(f"Delivery polling status: {completion}")
    delivered = [r for r in final_rows.values() if r.get("status") == "success"]
    exhausted = [r for r in final_rows.values() if r.get("status") == "failed"]
    attempts = sum(r.get("attempt_count", 0) for r in final_rows.values())
    print(f"\nDELIVERY ({completion}): observed={len(final_rows)}/{len(event_ids)} success={len(delivered)} failed={len(exhausted)} total_attempts={attempts}")
    if final_rows:
        recovery = sum(1 for r in delivered if r.get("attempt_count", 0) > 1)
        print(f"Recovered after retry: {recovery} successful deliveries ({(100*recovery/len(final_rows)):.2f}% of observed deliveries)")
        if done:
            print(f"Final delivery success: {100*len(delivered)/len(final_rows):.2f}%")
        else:
            print("Final delivery success: not calculated because polling was incomplete.")
        print(f"Average attempts per observed delivery: {attempts/len(final_rows):.2f}")
    print("\nNOTE: publish latency is client-to-API latency. First-attempt dispatch latency is calculated from receiver logs.")
    print(f"Receiver log: benchmarks/receiver-events.jsonl (filter benchmark_id={run_id})")
    print("If observed deliveries are fewer than accepted events, check API pagination and worker/broker health before reporting results.")


if __name__ == "__main__":
    main()
