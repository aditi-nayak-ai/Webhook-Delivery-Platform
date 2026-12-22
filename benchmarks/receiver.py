"""Controlled webhook receiver for benchmark runs."""

import argparse
import hmac
import json
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

LOG_PATH = Path("benchmarks/receiver-events.jsonl")
LOCK = threading.Lock()
SEEN = {}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_GET(self):
        if self.path != "/__benchmark_logs":
            self.send_error(404)
            return

        expected_token = os.environ.get("BENCHMARK_LOG_TOKEN", "")
        supplied_token = self.headers.get("Authorization", "")

        if not expected_token or not hmac.compare_digest(
            supplied_token, f"Bearer {expected_token}"
        ):
            self.send_error(401, "Unauthorized")
            return

        if LOG_PATH.exists():
            content = LOG_PATH.read_bytes()
        else:
            content = b""

        self.send_response(200)
        self.send_header("Content-Type", "application/jsonl")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def do_POST(self):
        try:
            size = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self.send_error(400, "Invalid Content-Length")
            return

        if size < 0 or size > 1_048_576:
            self.send_error(413, "Request body too large")
            return

        raw = self.rfile.read(size)

        if len(raw) != size:
            self.send_error(400, "Incomplete request body")
            return

        received_ms = time.time_ns() / 1_000_000

        try:
            payload = json.loads(raw or b"{}")
        except json.JSONDecodeError:
            payload = {}

        benchmark_id = str(payload.get("benchmark_id", "unknown"))
        sequence = str(payload.get("sequence", "unknown"))
        key = (benchmark_id, sequence)

        with LOCK:
            attempt = SEEN.get(key, 0) + 1
            SEEN[key] = attempt

            sent_at = payload.get("sent_at_epoch_ms")

            record = {
                "benchmark_id": benchmark_id,
                "sequence": sequence,
                "attempt": attempt,
                "received_at_epoch_ms": received_ms,
                "sent_at_epoch_ms": sent_at,
                "publish_to_receiver_ms": (
                    received_ms - sent_at
                    if isinstance(sent_at, (int, float))
                    else None
                ),
                "path": self.path,
                "payload_bytes": len(raw),
            }

            LOG_PATH.parent.mkdir(parents=True, exist_ok=True)

            with LOG_PATH.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(record) + "\n")

        if self.path == "/slow":
            time.sleep(2)

        if self.path == "/fail":
            code, body = 500, b"intentional benchmark failure"
        elif self.path == "/flaky" and attempt == 1:
            code, body = 503, b"intentional first-attempt failure"
        elif self.path in ("/ok", "/flaky", "/slow"):
            code, body = 200, b"ok"
        else:
            self.send_error(404, "Unknown benchmark route")
            return

        self.send_response(code)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args):
        print("receiver:", fmt % args)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=None)
    args = parser.parse_args()

    port = args.port or int(os.environ.get("PORT", "9001"))

    print(f"Benchmark receiver listening on 0.0.0.0:{port}")
    print("Routes: /ok, /fail, /flaky, /slow")
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()