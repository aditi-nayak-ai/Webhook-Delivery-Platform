# Webhook platform benchmark kit

This kit measures the repository's actual Django API + PostgreSQL + Redis + Celery path. It does not invent production traffic metrics.

## 1. Start the stack with a benchmark-only throttle override

Create the environment file first:

```bash
cp .env.example .env
```

On PowerShell, use `Copy-Item .env.example .env` instead. Change the development `SECRET_KEY` and database password in `.env` before starting.

The normal DRF user throttle is 120/minute. The benchmark overlay raises it to 6,000/minute so a 500/1,000-event run is not dominated by expected HTTP 429 responses. Never use the overlay in production.

```bash
docker compose -f docker-compose.yml -f docker-compose.benchmark.yml up --build -d
docker compose exec web python manage.py migrate
```

Create a benchmark account once:

```bash
docker compose exec web python manage.py shell -c "from app.users.models import User; User.objects.get_or_create(username='benchuser', defaults={'email':'bench@example.test'}); u=User.objects.get(username='benchuser'); u.set_password('REPLACE_WITH_A_UNIQUE_LOCAL_PASSWORD'); u.save()"
```

## 2. Start the controlled receiver

In a separate terminal:

```bash
python benchmarks/receiver.py --port 9001
```

Expose port 9001 temporarily with a tunnel such as `ngrok http 9001`. The webhook serializer intentionally rejects localhost/private IP targets as SSRF protection, so use the tunnel's public HTTPS URL. Keep the receiver running throughout the test.

Routes:

- `/ok`: always returns HTTP 200.
- `/fail`: always returns HTTP 500; exercises retry exhaustion.
- `/flaky`: first attempt per event returns HTTP 503, later attempts return HTTP 200; exercises retry recovery.
- `/slow`: waits 2 seconds then returns HTTP 200; exercises slow endpoint behavior.

## 3. Run the benchmark

Install the only client dependency if needed:

```bash
python -m pip install requests
```

Run 100, 500, then 1,000 requests (one run at a time):

```bash
python benchmarks/run_benchmark.py --base-url http://localhost:8000 --username benchuser --receiver-url https://YOUR-PUBLIC-TUNNEL/ok --requests 100 --concurrency 5 --mode ok
python benchmarks/run_benchmark.py --base-url http://localhost:8000 --username benchuser --receiver-url https://YOUR-PUBLIC-TUNNEL/flaky --requests 100 --concurrency 5 --mode flaky
python benchmarks/run_benchmark.py --base-url http://localhost:8000 --username benchuser --receiver-url https://YOUR-PUBLIC-TUNNEL/fail --requests 100 --concurrency 5 --mode fail
python benchmarks/run_benchmark.py --base-url http://localhost:8000 --username benchuser --receiver-url https://YOUR-PUBLIC-TUNNEL/slow --requests 100 --concurrency 5 --mode slow
```

Replace `YOUR-PUBLIC-TUNNEL` with the hostname printed by your tunnel. The `--mode` label is descriptive; the URL path determines receiver behavior.

For scale runs, change `--requests 100` to `500` and `1000`. Try concurrency 1, 5, 10 and 20 as separate runs. Avoid running multiple benchmark clients simultaneously.

## 4. Calculate first-attempt dispatch latency

The run prints a run ID. Use it to calculate p50/p95/p99 from the receiver's timestamped JSONL log:

```bash
python benchmarks/analyze_receiver_log.py --run-id YOUR_RUN_ID
```

This measures publish-to-first-receiver latency: client event creation timestamp through API ingress, queue wait, worker execution and outbound network. It is a practical end-to-end proxy, not a pure internal-only latency. The receiver and benchmark client run on the same machine, so their wall clocks are comparable.

## 5. Capture environment and results

Record these with every run:

- Git commit / source version
- CPU, RAM, OS, Docker version
- PostgreSQL and Redis container versions
- Celery worker concurrency (`celery -A core inspect stats`)
- Request count and client concurrency
- Receiver mode and tunnel provider
- Accepted/rejected API requests, API p50/p95/p99, accepted events/sec
- Observed delivery count, final success %, attempts, retry recovery count
- First-attempt receiver p50/p95/p99

Useful commands:

```bash
docker compose ps
docker compose logs --since=10m web worker redis db
docker compose exec worker celery -A core inspect stats
docker compose exec redis redis-cli INFO stats
docker compose exec redis redis-cli LLEN celery
```

The Redis `LLEN celery` command only reflects a list queue if the configured broker uses that queue name/transport representation; do not treat it as a universal Celery backlog metric. Celery inspect stats and broker-specific monitoring are more reliable.

## Measurement caveats

- The app's default user throttle is 120/minute; benchmark settings override it to 6,000/minute for local tests only.
- The worker's `safe_post()` HTTP client has a 5-second timeout and disables redirects and environment proxies. `/slow` uses a 2-second delay and should normally return successfully.
- The task retries up to 3 times after the initial attempt, with countdowns 2, 4 and 8 seconds based on `2 ** attempt_count`. The code has no jitter or DLQ.
- A failed row may remain `failed` while a Celery retry is waiting. Do not count it as terminal until it succeeds, reaches 4 attempts, or returns a non-retryable 4xx.
- The receiver is exposed publicly through a tunnel. Use only synthetic payloads and a disposable benchmark secret. Stop the tunnel after testing.
- A 100/500/1,000-request run is a controlled load test, not proof of sustained production capacity or daily/monthly event volume.
- Do not claim 99.9% availability from a single benchmark. Availability requires a defined observation window and monitoring of successful service requests over total eligible requests.
