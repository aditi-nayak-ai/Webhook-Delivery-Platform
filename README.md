# Webhook Delivery Platform
 
An event-driven backend service, built with Django, that delivers webhooks to external endpoints asynchronously with HMAC-signed payloads, automatic retries and delivery tracking.
 
## Table of Contents
 
- [Overview](#overview)
- [Features](#features)
- [Architecture](#architecture)
- [Tech Stack](#tech-stack)
- [Project Structure](#project-structure)
- [Getting Started](#getting-started)
- [API Reference](#api-reference)
- [Testing and Performance](#testing-and-performance)
- [Application Screenshots](#application-screenshots)
- [Roadmap](#roadmap)
- [Author](#author)
 
## Overview
 
The platform lets clients register webhook endpoints, publish events and track the delivery of each payload. Delivery runs in background workers, so the API stays responsive while external receivers are slow or unavailable. The design follows the asynchronous notification pattern used by services such as Stripe and GitHub.
 
## Features
 
- **Webhook registration:** subscribe an endpoint to an event type with its own signing secret.
- **Event publishing:** publish a JSON payload through a REST endpoint.
- **Asynchronous delivery:** Celery workers consume jobs queued in Redis.
- **Automatic retries:** failed deliveries are retried with exponential backoff.
- **Payload signing:** each request carries an HMAC-SHA256 signature in the `X-Webhook-Signature` header.
- **Controlled outbound requests:** deliveries go through `core/safe_http.py`, and redirects are not followed.
- **Delivery tracking:** status (pending, success, failed), response codes, retry attempts and timestamps.
- **Authentication:** API access is secured with JWT.
 
## Architecture
 
```mermaid
flowchart TD
    A[Client] --> B[Django REST API]
    B --> C[(PostgreSQL)]
    B --> D[(Redis Queue)]
    D --> E[Celery Workers]
    E --> F[Webhook Receiver]
    E --> C
```
 
## Tech Stack
 
| Layer | Technology |
|---|---|
| Backend | Python 3.11, Django, Django REST Framework |
| Database | PostgreSQL |
| Asynchronous processing | Celery, Redis |
| Security | JWT, HMAC-SHA256 |
| Deployment | Docker, Gunicorn |
 
## Project Structure
 
```
.
├── app/
│   ├── users/
│   ├── webhooks/
│   ├── events/
│   └── deliveries/
├── core/
│   ├── settings.py
│   ├── celery.py
│   ├── safe_http.py
│   └── utils.py
├── benchmarks/
├── docker-compose.yml
└── manage.py
```
 
## Getting Started
 
### Prerequisites
 
- Docker and Docker Compose
- Git
 
### Installation
 
### 1. Clone the repository
 
```bash
git clone https://github.com/aditi-nayak-ai/Webhook-Delivery-Platform.git
cd Webhook-Delivery-Platform
```
 
### 2. Configure environment variables
 
Create a `.env` file from the example:
 
```bash
cp .env.example .env
```
 
On Windows PowerShell:
 
```powershell
Copy-Item .env.example .env
```
 
Then set these values in `.env`:
 
| Variable | Description | Example |
|---|---|---|
| `SECRET_KEY` | Django secret key | a long random string |
| `DATABASE_URL` | PostgreSQL connection string | `postgresql://USER:PASSWORD@db:5432/DB_NAME` |
| `REDIS_URL` | Redis connection string | `redis://redis:6379/0` |
| `POSTGRES_DB` | PostgreSQL database name | `webhook_platform` |
| `POSTGRES_USER` | PostgreSQL username | `webhook_platform` |
| `POSTGRES_PASSWORD` | PostgreSQL password | `webhook_platform` |
 
Generate a secret key with:
 
```bash
python -c "import secrets; print(secrets.token_urlsafe(50))"
```
 
The hostnames `db` and `redis` refer to Docker Compose services. Never commit `.env` to version control.
 
### 3. Start the services
 
```bash
docker compose up --build
```
 
### 4. Create an admin user
 
After the services are running, open a second terminal:
 
```bash
docker compose exec web python manage.py createsuperuser
```
 
## API Reference
 
| Method | Endpoint | Description |
|---|---|---|
| POST | `/api/webhooks/` | Register a webhook |
| GET | `/api/webhooks/` | List webhooks |
| POST | `/api/events/` | Publish an event |
| GET | `/api/deliveries/` | View delivery logs |
 
**Register a webhook**
 
```json
{
  "url": "https://example.com/webhook",
  "event_type": "payment.success",
  "secret": "my-local-test-secret-123"
}
```
 
**Publish an event**
 
```json
{
  "event_type": "payment.success",
  "payload": { "amount": 1000, "currency": "INR" }
}
```
 
## Testing and Performance
 
### Automated Tests
 
All 54 tests pass using Django's test runner. Ruff lint checks also pass.
 
```bash
docker compose exec web python manage.py test --noinput
```
 **54 automated tests passing** <img width="1555" height="237" alt="automated-tests-54-passed" src="https://github.com/user-attachments/assets/8ca6492c-e48b-4393-852b-e4078d8e609a" />
 
### Code Coverage
 
Overall statement coverage is **96%** (869 of 903 statements). This total includes test files and migrations. `core/safe_http.py` is at 94%.
 
**Coverage report showing 96 percent** <img width="857" height="841" alt="code-coverage-96-percent" src="https://github.com/user-attachments/assets/99ea0b19-8e16-417c-9392-e75c366816ab" />

### API Benchmark
 
50 sequential event-creation requests. This measures API performance only, not end-to-end delivery.
 
| Metric | Result |
|---|---:|
| Successful requests | 50 / 50 |
| Average latency | 149.48 ms |
| Median (P50) | 64.91 ms |
| P95 | 266.06 ms |
| Maximum | 2,028.50 ms |
| Throughput | 6.63 requests/sec |
 
The average is well above the median mainly because of two slow requests at the end of the run (1.4 s and 2.0 s).
 
**Latency results for 50 API requests** <img width="1527" height="895" alt="api-benchmark-50-requests" src="https://github.com/user-attachments/assets/44ab2e3b-4525-4edd-9966-1e5ca7af929d" />
 
### End-to-End Delivery Reliability
 
Tests used the deployed Django API, Celery worker, Redis, PostgreSQL and an HTTPS benchmark receiver. Each scenario was a separate run.
 
| Scenario | Events accepted | Successful | Failed | Total attempts | Average attempts |
|---|---:|---:|---:|---:|---:|
| Healthy receiver (`ok`) | 9 / 10 | 9 | 0 | 9 | 1.00 |
| Transient failure (`flaky`) | 5 / 5 | 5 | 0 | 10 | 2.00 |
| Persistent failure (`fail`) | 3 / 3 | 0 | 3 | 12 | 4.00 |
 
- All 5 transient-failure deliveries recovered on retry.
- All 3 persistent failures reached the final failed state after 4 attempts (1 initial and 3 retries).
- In the healthy run, one publish request failed with a client-side SSL connection error. The other 9 events were all delivered.
 
### End-to-End Latency
 
Time from event publishing to the receiver's first observed request, across 9 deliveries.
 
| P50 | P95 | P99 | Maximum |
|---:|---:|---:|---:|
| 7,630.21 ms | 14,448.80 ms | 15,211.76 ms | 15,402.51 ms |
 
This includes client-to-API ingress, queueing, worker processing and network time, so it is not isolated worker latency. With a small sample on a free-tier deployment, it is not a capacity or latency guarantee.
 
**End-to-end dispatch latency output** <img width="1876" height="82" alt="e2e-dispatch-latency" src="https://github.com/user-attachments/assets/2cae46fd-5a65-401c-96bf-d14fbacadef0" />
 
## Application Screenshots
 
<img width="1920" height="1080" alt="Application screenshot 1" src="https://github.com/user-attachments/assets/338c899f-aeb9-48ea-a40c-b706ba21207b" />
 
<img width="1920" height="1080" alt="Application screenshot 2" src="https://github.com/user-attachments/assets/e58d57a4-0b1f-40b1-b27f-b0a59b8b15ce" />
 
<img width="1920" height="1080" alt="Application screenshot 3" src="https://github.com/user-attachments/assets/902429c9-8f5a-4207-8c63-6ead97f4f660" />
 
## Roadmap
 
- Dead letter queue (DLQ)
- Retry dashboard
- Rate limiting
- OpenAPI / Swagger documentation
- Monitoring and alerting
 
## Author

**Aditi Nayak** — Software Developer | Python Backend Developer

B.Tech Computer Science graduate (2025) interested in backend engineering, API development, and building secure, reliable software systems.

**Technical interests:** Python, Django REST Framework, FastAPI, PostgreSQL, Redis, Docker, REST APIs, and backend system design.

- GitHub: [aditi-nayak-ai](https://github.com/aditi-nayak-ai)
- LinkedIn: [Aditi Nayak](https://linkedin.com/in/aditinayak)
- Portfolio: [View Portfolio](https://aditi-nayak-ai.github.io/Portfolio)
