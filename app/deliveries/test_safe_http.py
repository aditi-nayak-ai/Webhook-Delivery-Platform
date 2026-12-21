
"""Security tests for DNS-pinned webhook HTTP transport.

DNS and socket operations are mocked. No real external network calls.
"""

import socket
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from requests.exceptions import ConnectionError, InvalidURL, SSLError

from core.safe_http import (
    _PinnedHTTPConnection,
    _PinnedHTTPConnectionPool,
    _PinnedHTTPSConnectionPool,
    _PinnedIPAdapter,
    safe_post,
)


def make_request(url):
    return SimpleNamespace(url=url)


def dns_answer(ip, port=443):
    return (
        socket.AF_INET,
        socket.SOCK_STREAM,
        6,
        "",
        (ip, port),
    )


class PinnedAdapterTests(TestCase):

    def setUp(self):
        self.adapter = _PinnedIPAdapter()

    def tearDown(self):
        self.adapter.close()

    @patch("core.safe_http.socket.getaddrinfo")
    def test_public_dns_creates_https_pinned_pool(self, mock_dns):
        mock_dns.return_value = [dns_answer("8.8.8.8")]

        pool = self.adapter.get_connection_with_tls_context(
            make_request("https://example.com/hook"),
            verify=True,
        )

        self.assertIsInstance(pool, _PinnedHTTPSConnectionPool)
        self.assertEqual(pool.host, "example.com")
        self.assertEqual(pool.conn_kw["pinned_ip"], "8.8.8.8")
        self.assertEqual(pool.assert_hostname, "example.com")

    @patch("core.safe_http.socket.getaddrinfo")
    def test_public_dns_creates_http_pinned_pool(self, mock_dns):
        mock_dns.return_value = [dns_answer("8.8.8.8", 80)]

        pool = self.adapter.get_connection_with_tls_context(
            make_request("http://example.com/hook"),
            verify=True,
        )

        self.assertIsInstance(pool, _PinnedHTTPConnectionPool)
        self.assertEqual(pool.conn_kw["pinned_ip"], "8.8.8.8")

    @patch("core.safe_http.socket.getaddrinfo")
    def test_public_ipv4_literal_skips_dns(self, mock_dns):
        pool = self.adapter.get_connection_with_tls_context(
            make_request("http://8.8.8.8/hook"),
            verify=True,
        )

        mock_dns.assert_not_called()
        self.assertEqual(pool.conn_kw["pinned_ip"], "8.8.8.8")

    def test_public_ipv6_literal_is_accepted(self):
        pool = self.adapter.get_connection_with_tls_context(
            make_request("https://[2001:4860:4860::8888]/hook"),
            verify=True,
        )

        self.assertEqual(
            pool.conn_kw["pinned_ip"],
            "2001:4860:4860::8888",
        )

    def test_loopback_ip_is_rejected(self):
        with self.assertRaises(ConnectionError):
            self.adapter.get_connection_with_tls_context(
                make_request("http://127.0.0.1/hook"),
                verify=True,
            )

    def test_private_ip_is_rejected(self):
        with self.assertRaises(ConnectionError):
            self.adapter.get_connection_with_tls_context(
                make_request("http://192.168.1.10/hook"),
                verify=True,
            )

    def test_link_local_ip_is_rejected(self):
        with self.assertRaises(ConnectionError):
            self.adapter.get_connection_with_tls_context(
                make_request("http://169.254.1.10/hook"),
                verify=True,
            )

    @patch("core.safe_http.socket.getaddrinfo")
    def test_mixed_public_and_private_dns_is_rejected(self, mock_dns):
        mock_dns.return_value = [
            dns_answer("8.8.8.8"),
            dns_answer("127.0.0.1"),
        ]

        with self.assertRaises(ConnectionError):
            self.adapter.get_connection_with_tls_context(
                make_request("https://example.com/hook"),
                verify=True,
            )

    @patch("core.safe_http.socket.getaddrinfo")
    def test_dns_resolution_failure_is_rejected(self, mock_dns):
        mock_dns.side_effect = socket.gaierror("DNS failure")

        with self.assertRaisesRegex(
            ConnectionError,
            "could not be resolved",
        ):
            self.adapter.get_connection_with_tls_context(
                make_request("https://example.com/hook"),
                verify=True,
            )

    @patch("core.safe_http.socket.getaddrinfo")
    def test_empty_dns_response_is_rejected(self, mock_dns):
        mock_dns.return_value = []

        with self.assertRaisesRegex(
            ConnectionError,
            "no valid public IP",
        ):
            self.adapter.get_connection_with_tls_context(
                make_request("https://example.com/hook"),
                verify=True,
            )

    @patch("core.safe_http.socket.getaddrinfo")
    def test_invalid_dns_address_is_rejected(self, mock_dns):
        mock_dns.return_value = [
            (
                socket.AF_INET,
                socket.SOCK_STREAM,
                6,
                "",
                ("invalid-ip", 443),
            )
        ]

        with self.assertRaisesRegex(
            ConnectionError,
            "invalid IP",
        ):
            self.adapter.get_connection_with_tls_context(
                make_request("https://example.com/hook"),
                verify=True,
            )

    def test_tls_verification_cannot_be_disabled(self):
        with self.assertRaises(SSLError):
            self.adapter.get_connection_with_tls_context(
                make_request("https://example.com/hook"),
                verify=False,
            )

    def test_proxy_is_rejected(self):
        with self.assertRaises(InvalidURL):
            self.adapter.get_connection_with_tls_context(
                make_request("https://example.com/hook"),
                verify=True,
                proxies={
                    "https": "http://127.0.0.1:8080"
                },
            )

    def test_unsupported_scheme_is_rejected(self):
        with self.assertRaises(InvalidURL):
            self.adapter.get_connection_with_tls_context(
                make_request("ftp://example.com/hook"),
                verify=True,
            )

    def test_missing_hostname_is_rejected(self):
        with self.assertRaises(InvalidURL):
            self.adapter.get_connection_with_tls_context(
                make_request("http:///hook"),
                verify=True,
            )

    def test_embedded_credentials_are_rejected(self):
        with self.assertRaises(InvalidURL):
            self.adapter.get_connection_with_tls_context(
                make_request("https://user:pass@example.com/hook"),
                verify=True,
            )

    def test_invalid_port_is_rejected(self):
        with self.assertRaises(InvalidURL):
            self.adapter.get_connection_with_tls_context(
                make_request("https://example.com:bad/hook"),
                verify=True,
            )


class PinnedConnectionTests(TestCase):

    @patch("core.safe_http.urllib3_connection.create_connection")
    def test_connection_uses_pinned_ip(self, mock_connect):
        expected_socket = object()
        mock_connect.return_value = expected_socket

        connection = _PinnedHTTPConnection(
            host="example.com",
            port=80,
            pinned_ip="8.8.8.8",
        )

        result = connection._new_conn()

        self.assertIs(result, expected_socket)
        self.assertEqual(
            mock_connect.call_args.args[0],
            ("8.8.8.8", 80),
        )

    @patch("core.safe_http.urllib3_connection.create_connection")
    def test_socket_timeout_is_converted(self, mock_connect):
        from urllib3.exceptions import ConnectTimeoutError

        mock_connect.side_effect = TimeoutError("timed out")

        connection = _PinnedHTTPConnection(
            host="example.com",
            port=80,
            pinned_ip="8.8.8.8",
        )

        with self.assertRaises(ConnectTimeoutError):
            connection._new_conn()

    @patch("core.safe_http.urllib3_connection.create_connection")
    def test_os_error_is_converted(self, mock_connect):
        from urllib3.exceptions import NewConnectionError

        mock_connect.side_effect = OSError("network unreachable")

        connection = _PinnedHTTPConnection(
            host="example.com",
            port=80,
            pinned_ip="8.8.8.8",
        )

        with self.assertRaises(NewConnectionError):
            connection._new_conn()


class SafePostTests(TestCase):

    @patch("core.safe_http.requests.Session")
    def test_safe_post_disables_redirects(self, mock_session_class):
        session = mock_session_class.return_value.__enter__.return_value
        session.post.return_value = Mock(
            status_code=200,
            text="OK",
        )

        response = safe_post(
            "https://example.com/hook",
            json={"event": "test"},
            headers={"X-Webhook-Signature": "signature"},
            timeout=7,
        )

        self.assertEqual(response.status_code, 200)

        self.assertFalse(session.trust_env)

        session.post.assert_called_once_with(
            "https://example.com/hook",
            json={"event": "test"},
            headers={"X-Webhook-Signature": "signature"},
            timeout=7,
            allow_redirects=False,
        )

    @patch("core.safe_http.requests.Session")
    def test_safe_post_uses_default_timeout(self, mock_session_class):
        session = mock_session_class.return_value.__enter__.return_value

        safe_post(
            "https://example.com/hook",
            json={},
            headers={},
        )

        self.assertEqual(
            session.post.call_args.kwargs["timeout"],
            5,
        )

        self.assertFalse(
            session.post.call_args.kwargs["allow_redirects"]
        )

    @patch("core.safe_http.requests.Session")
    def test_safe_post_mounts_pinned_adapter_for_both_schemes(
        self,
        mock_session_class,
    ):
        session = mock_session_class.return_value.__enter__.return_value

        safe_post(
            "https://example.com/hook",
            json={},
            headers={},
        )

        mounted = {
            item.args[0]: item.args[1]
            for item in session.mount.call_args_list
        }

        self.assertIn("http://", mounted)
        self.assertIn("https://", mounted)
        self.assertIs(mounted["http://"], mounted["https://"])
        self.assertIsInstance(mounted["https://"], _PinnedIPAdapter)
