"""Tests for send_webhook_task delivery, retry, signing, and status tracking.

Outbound HTTP is mocked at the task boundary (core.safe_http.safe_post).
DNS resolution and socket pinning are tested separately in core.safe_http tests.
"""

import hashlib
import hmac
import json
from unittest.mock import Mock, patch

from celery.exceptions import Retry
from django.test import TestCase, override_settings

from app.deliveries.models import Delivery
from app.deliveries.tasks import send_webhook_task
from app.events.models import Event
from app.users.models import User
from app.webhooks.models import Webhook
from core.utils import encrypt_secret

PLAINTEXT_SECRET = "a-sufficiently-long-plaintext-secret"


@override_settings(CELERY_TASK_ALWAYS_EAGER=True, CELERY_TASK_EAGER_PROPAGATES=True)
class SendWebhookTaskTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="tester", password="pass12345")
        self.webhook = Webhook.objects.create(
            user=self.user,
            url="https://example.com/hook",
            event_type="payment.success",
            secret=encrypt_secret(PLAINTEXT_SECRET),
        )
        self.event = Event.objects.create(
            event_type="payment.success",
            payload={"amount": 1000, "currency": "INR"},
        )

    @patch("app.deliveries.tasks.safe_post")
    def test_successful_delivery_marks_status_success(self, mock_post):
        mock_post.return_value = Mock(status_code=200, text="OK")
        mock_post.return_value.raise_for_status = Mock()

        send_webhook_task.apply(args=(self.webhook.id, self.event.id))

        delivery = Delivery.objects.get(webhook=self.webhook, event=self.event)
        self.assertEqual(delivery.status, "success")
        self.assertEqual(delivery.response_code, 200)
        self.assertEqual(delivery.attempt_count, 1)
        self.assertIsNotNone(delivery.last_attempt_at)

    @patch("app.deliveries.tasks.safe_post")
    def test_signature_header_is_correct_hmac_sha256(self, mock_post):
        mock_post.return_value = Mock(status_code=200, text="OK")
        mock_post.return_value.raise_for_status = Mock()

        send_webhook_task.apply(args=(self.webhook.id, self.event.id))

        sent_headers = mock_post.call_args.kwargs["headers"]
        expected_signature = hmac.new(
            key=PLAINTEXT_SECRET.encode(),
            msg=json.dumps(self.event.payload, separators=(",", ":")).encode(),
            digestmod=hashlib.sha256,
        ).hexdigest()
        self.assertEqual(sent_headers["X-Webhook-Signature"], expected_signature)

    @patch("app.deliveries.tasks.safe_post")
    def test_delivery_sends_the_event_payload_as_json_body(self, mock_post):
        mock_post.return_value = Mock(status_code=200, text="OK")
        mock_post.return_value.raise_for_status = Mock()

        send_webhook_task.apply(args=(self.webhook.id, self.event.id))

        self.assertEqual(mock_post.call_args.kwargs["json"], self.event.payload)

    @patch("app.deliveries.tasks.safe_post")
    def test_http_error_response_marks_status_failed_and_retries(self, mock_post):
        import requests as requests_module

        mock_response = Mock(status_code=500, text="Internal Server Error")
        mock_response.raise_for_status.side_effect = requests_module.exceptions.HTTPError(
            response=mock_response
        )
        mock_post.return_value = mock_response

        with self.assertRaises(Retry):
            send_webhook_task.apply(args=(self.webhook.id, self.event.id), throw=True)

        delivery = Delivery.objects.get(webhook=self.webhook, event=self.event)
        self.assertEqual(delivery.status, "failed")
        self.assertEqual(delivery.response_code, 500)
        self.assertGreaterEqual(delivery.attempt_count, 1)

    @patch("app.deliveries.tasks.safe_post")
    def test_connection_error_marks_status_failed_and_retries(self, mock_post):
        import requests as requests_module

        mock_post.side_effect = requests_module.exceptions.ConnectionError(
            "DNS resolution failed"
        )

        with self.assertRaises(Retry):
            send_webhook_task.apply(args=(self.webhook.id, self.event.id), throw=True)

        delivery = Delivery.objects.get(webhook=self.webhook, event=self.event)
        self.assertEqual(delivery.status, "failed")
        self.assertIn("DNS resolution failed", delivery.response_body)

    @patch("app.deliveries.tasks.safe_post")
    def test_attempt_count_increments_on_repeated_calls(self, mock_post):
        mock_post.return_value = Mock(status_code=200, text="OK")
        mock_post.return_value.raise_for_status = Mock()

        send_webhook_task.apply(args=(self.webhook.id, self.event.id))
        send_webhook_task.apply(args=(self.webhook.id, self.event.id))

        delivery = Delivery.objects.get(webhook=self.webhook, event=self.event)
        self.assertEqual(delivery.attempt_count, 2)

    @patch("app.deliveries.tasks.safe_post")
    def test_response_body_is_truncated_to_1000_chars(self, mock_post):
        mock_post.return_value = Mock(status_code=200, text="x" * 5000)
        mock_post.return_value.raise_for_status = Mock()

        send_webhook_task.apply(args=(self.webhook.id, self.event.id))

        delivery = Delivery.objects.get(webhook=self.webhook, event=self.event)
        self.assertEqual(len(delivery.response_body), 1000)

    @patch("app.deliveries.tasks.safe_post")
    def test_http_400_does_not_retry(self, mock_post):
        import requests as requests_module

        mock_response = Mock(status_code=400, text="Bad Request")
        mock_response.raise_for_status.side_effect = requests_module.exceptions.HTTPError(
            response=mock_response
        )
        mock_post.return_value = mock_response

        send_webhook_task.apply(args=(self.webhook.id, self.event.id))

        delivery = Delivery.objects.get(webhook=self.webhook, event=self.event)
        self.assertEqual(delivery.status, "failed")
        self.assertEqual(delivery.response_code, 400)
        self.assertEqual(delivery.attempt_count, 1)
        mock_post.assert_called_once()

    @patch("app.deliveries.tasks.safe_post")
    def test_http_408_triggers_retry(self, mock_post):
        import requests as requests_module

        mock_response = Mock(status_code=408, text="Request Timeout")
        mock_response.raise_for_status.side_effect = requests_module.exceptions.HTTPError(
            response=mock_response
        )
        mock_post.return_value = mock_response

        with self.assertRaises(Retry):
            send_webhook_task.apply(args=(self.webhook.id, self.event.id), throw=True)

        delivery = Delivery.objects.get(webhook=self.webhook, event=self.event)
        self.assertEqual(delivery.status, "failed")
        self.assertEqual(delivery.response_code, 408)
        self.assertEqual(delivery.attempt_count, 1)
        mock_post.assert_called_once()

    @patch("app.deliveries.tasks.safe_post")
    def test_http_429_triggers_retry(self, mock_post):
        import requests as requests_module

        mock_response = Mock(status_code=429, text="Too Many Requests")
        mock_response.raise_for_status.side_effect = requests_module.exceptions.HTTPError(
            response=mock_response
        )
        mock_post.return_value = mock_response

        with self.assertRaises(Retry):
            send_webhook_task.apply(args=(self.webhook.id, self.event.id), throw=True)

        delivery = Delivery.objects.get(webhook=self.webhook, event=self.event)
        self.assertEqual(delivery.status, "failed")
        self.assertEqual(delivery.response_code, 429)
        self.assertEqual(delivery.attempt_count, 1)
        mock_post.assert_called_once()

    @patch("app.deliveries.tasks.safe_post")
    def test_retry_exhaustion_marks_delivery_failed(self, mock_post):
        import requests as requests_module

        mock_response = Mock(status_code=500, text="Server Error")
        mock_response.raise_for_status.side_effect = requests_module.exceptions.HTTPError(
            response=mock_response
        )
        mock_post.return_value = mock_response

        with self.assertRaises(requests_module.exceptions.HTTPError):
            send_webhook_task.apply(
                args=(self.webhook.id, self.event.id),
                throw=True,
                retries=3,
            )

        delivery = Delivery.objects.get(webhook=self.webhook, event=self.event)
        self.assertEqual(delivery.status, "failed")
        self.assertEqual(delivery.response_code, 500)
        self.assertEqual(delivery.attempt_count, 1)
        mock_post.assert_called_once()

    @patch("app.deliveries.tasks.safe_post")
    def test_http_redirect_is_not_followed_or_marked_success(self, mock_post):
        mock_post.return_value = Mock(status_code=302, text="Found")

        send_webhook_task.apply(args=(self.webhook.id, self.event.id), throw=True)

        delivery = Delivery.objects.get(webhook=self.webhook, event=self.event)
        self.assertEqual(delivery.status, "failed")
        self.assertEqual(delivery.response_code, 302)
        self.assertEqual(delivery.attempt_count, 1)
        mock_post.assert_called_once()
