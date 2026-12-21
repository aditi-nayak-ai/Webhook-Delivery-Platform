"""Controlled webhook receiver for local benchmark runs.

Run: python benchmarks/receiver.py --port 9001
Expose it temporarily with: ngrok http 9001
Use the public HTTPS URL plus /ok, /fail, /flaky or /slow as the webhook URL.
"""
import argparse
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

LOG_PATH = Path("benchmarks/receiver-events.jsonl")
LOCK = threading.Lock()
SEEN = {}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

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
            record = {
                "benchmark_id": benchmark_id,
                "sequence": sequence,
                "attempt": attempt,
                "received_at_epoch_ms": received_ms,
                "sent_at_epoch_ms": payload.get("sent_at_epoch_ms"),
                "publish_to_receiver_ms": (
                    received_ms - payload["sent_at_epoch_ms"]
                    if isinstance(payload.get("sent_at_epoch_ms"), (int, float))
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
    parser.add_argument("--port", type=int, default=9001)
    args = parser.parse_args()
    print(f"Benchmark receiver listening on 0.0.0.0:{args.port}")
    print("Routes: /ok (200), /fail (500), /flaky (first attempt 503, then 200), /slow (2s delay)")
    ThreadingHTTPServer(("0.0.0.0", args.port), Handler).serve_forever()
