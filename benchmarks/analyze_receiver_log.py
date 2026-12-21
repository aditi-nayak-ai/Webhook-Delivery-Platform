"""Summarize receiver-side first-attempt latency for one benchmark run."""
import argparse
import json


def pct(values, p):
    values = sorted(values)
    if not values:
        return None
    x = (len(values) - 1) * p / 100
    lo, hi = int(x), min(int(x) + 1, len(values) - 1)
    return values[lo] + (values[hi] - values[lo]) * (x - lo)


parser = argparse.ArgumentParser()
parser.add_argument("--run-id", required=True)
parser.add_argument("--file", default="benchmarks/receiver-events.jsonl")
args = parser.parse_args()
first = {}
with open(args.file, encoding="utf-8") as handle:
    for line_number, line in enumerate(handle, start=1):
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            print(f"Skipping malformed JSON at line {line_number}")
            continue
        if not isinstance(row, dict) or row.get("benchmark_id") != args.run_id:
            continue
        key = row.get("sequence")
        if key is not None and (key not in first or row.get("attempt", 999) < first[key].get("attempt", 999)):
            first[key] = row
latencies = [r["publish_to_receiver_ms"] for r in first.values() if isinstance(r.get("publish_to_receiver_ms"), (int, float))]
print(f"First attempts observed: {len(latencies)}")
if latencies:
    print(f"Publish-to-first-receiver latency: p50={pct(latencies,50):.2f}ms p95={pct(latencies,95):.2f}ms p99={pct(latencies,99):.2f}ms max={max(latencies):.2f}ms")
    print("This includes client-to-API ingress plus queue/worker/network time; it is not an isolated worker-only latency.")
