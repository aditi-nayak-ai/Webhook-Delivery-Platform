# 🚀 Webhook Delivery Platform

A production-grade **event-driven backend system** built with Django that enables reliable, secure, and scalable webhook delivery to external services.

This system mimics real-world architectures used in platforms like Stripe and GitHub for handling asynchronous event notifications.

---

## 📌 Overview

The Webhook Delivery Platform allows clients to:

- Register webhook endpoints  
- Publish events  
- Deliver payloads to external systems  
- Retry failed deliveries automatically  
- Verify authenticity using HMAC signatures  
- Track delivery status and logs  

---

## 🏗️ Architecture
Client → Django API → Event Creation
↓
PostgreSQL
↓
Redis Queue
↓
Celery Workers
↓
Webhook Delivery 


---

## ⚙️ Tech Stack

### Backend
- Django  
- Django REST Framework  

### Database
- PostgreSQL  

### Async Processing
- Celery  
- Redis  

### Deployment
- Docker  
- Gunicorn  

### Security
- HMAC Signature Verification  
- JWT Authentication  

---

## 📂 Project Structure
webhook_platform/
```
apps/
users/
webhooks/
events/
deliveries/

core/
settings.py
celery.py
utils.py

docker-compose.yml
manage.py
```
---

## 🔑 Core Features

### 1. Webhook Registration

- POST /api/webhooks
---

### 2. Event Publishing

- POST /api/events
---

### 3. Asynchronous Delivery System

- Events are queued using Redis  
- Celery workers process delivery  
- Non-blocking API design  

---

### 4. Retry Mechanism

- Automatic retries on failure  
- Exponential backoff strategy  
- Fault-tolerant system  

---

### 5. Secure Webhooks (HMAC)

Each request includes:


X-Webhook-Signature


Generated using SHA256 to ensure payload integrity.

---

### 6. Delivery Tracking

Track:

- status (pending, success, failed)  
- response codes  
- retry attempts  
- timestamps  

---

## 🧠 System Design Highlights

- Event-driven architecture  
- Decoupled services (API + workers)  
- Scalable background processing  
- Fault tolerance & retry logic  

---

## 🚀 Getting Started

### 1. Clone Repository

```bash
git clone https://github.com/your-username/webhook-platform.git
cd webhook-platform
```
### 2. Run with Docker
```
docker-compose up --build
```
### 3. Apply Migrations
```                                                                                                                                                                                   
docker-compose exec web python manage.py migrate
```
### 4. Create Superuser
```
docker-compose exec web python manage.py createsuperuser
```
### 🔌 API Endpoints
Method	Endpoint	Description
POST	/api/webhooks/	Register webhook
GET	/api/webhooks/	List webhooks
POST	/api/events/	Trigger event
GET	/api/deliveries/	View delivery logs

### 🧪 Testing Example
```
Register Webhook
{
  "url": "https://example.com/webhook",
  "event_type": "payment.success",
  "secret": "mysecret"
}
Trigger Event
{
  "event_type": "payment.success",
  "payload": {
    "amount": 1000,
    "currency": "INR"
  }
}
```

## 📊 Testing & Performance Benchmarks

### Automated Quality Checks

- **54 automated tests passed** using Django's test suite.
- **97% overall statement coverage** across 898 statements.
- **100% statement coverage** for `core/safe_http.py`.
- Ruff lint checks passed.

### API Benchmark

A separate API-only benchmark was run with 50 sequential requests. These figures measure event-creation API performance, not end-to-end webhook delivery.

| Metric | Result |
|---|---:|
| Requests | 50 |
| Successful requests | 50 |
| Errors | 0 |
| Average latency | 149.48 ms |
| Median latency (P50) | 64.91 ms |
| P95 latency | 266.06 ms |
| Throughput | 6.63 requests/sec |

### End-to-End Delivery Reliability

End-to-end tests used the deployed Django API, Celery worker, Redis broker, PostgreSQL database, and HTTPS benchmark receiver. Results below are from separate test runs; sample sizes are intentionally shown.

| Scenario | Events accepted | Successful deliveries | Failed deliveries | Total attempts | Average attempts |
|---|---:|---:|---:|---:|---:|
| Successful receiver (`ok`) | 9/10 | 9 | 0 | 9 | 1.00 |
| Transient failure then recovery (`flaky`) | 5/5 | 5 | 0 | 10 | 2.00 |
| Persistent server failure (`fail`) | 3/3 | 0 | 3 | 12 | 4.00 |

**Retry behaviour verified**

- **Transient failure recovery:** all 5 deliveries recovered after the receiver's initial failure (100% recovery in this test run).
- **Retry exhaustion:** all 3 persistently failing deliveries reached the final failed state after 4 attempts each (1 initial attempt + 3 retries).
- **Successful delivery:** all 9 observed deliveries reached the receiver successfully. One of the 10 event-publish requests encountered a client-side SSL connection error, so this result is 9/9 observed deliveries—not 10/10 requested events.

### End-to-End Latency

For the successful-delivery run, publish-to-first-receiver latency was measured for 9 deliveries:

| Metric | Result |
|---|---:|
| P50 | 7,630.21 ms |
| P95 | 14,448.80 ms |
| P99 | 15,211.76 ms |
| Maximum | 15,402.51 ms |

This is the elapsed time from event publishing to the receiver's first observed request. It includes client-to-API ingress, queueing, worker processing, and network time; it is **not** isolated Celery worker execution latency. These measurements came from a small sample on a free-tier deployment and should not be interpreted as a production capacity or latency guarantee.

The API-only benchmark and end-to-end measurements use different test runs and workloads; they should not be compared as equivalent latency measurements.

---

### 📈 Future Enhancements
- Dead Letter Queue (DLQ)
- Webhook retry dashboard
- Rate limiting
- OpenAPI / Swagger docs
- Monitoring & alerting

### Screenshot

<img width="1920" height="1080" alt="Screenshot (386)" src="https://github.com/user-attachments/assets/338c899f-aeb9-48ea-a40c-b706ba21207b" />

<img width="1920" height="1080" alt="Screenshot (391)" src="https://github.com/user-attachments/assets/e58d57a4-0b1f-40b1-b27f-b0a59b8b15ce" />

<img width="1920" height="1080" alt="Screenshot (390)" src="https://github.com/user-attachments/assets/902429c9-8f5a-4207-8c63-6ead97f4f660" />

### 👩‍💻 Author - Aditi Nayak
