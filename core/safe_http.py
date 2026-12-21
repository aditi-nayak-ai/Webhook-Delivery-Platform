
import ipaddress
import os
import socket
from urllib.parse import urlsplit

import requests
from requests.adapters import HTTPAdapter
from requests.exceptions import ConnectionError, InvalidURL, SSLError
from requests.utils import select_proxy
from urllib3.connection import HTTPConnection, HTTPSConnection
from urllib3.connectionpool import HTTPConnectionPool, HTTPSConnectionPool
from urllib3.util import connection as urllib3_connection


class _PinnedConnectionMixin:
    def __init__(self, *args, pinned_ip, **kwargs):
        self._pinned_ip = str(ipaddress.ip_address(pinned_ip))
        super().__init__(*args, **kwargs)

    def _new_conn(self):
        try:
            return urllib3_connection.create_connection(
                (self._pinned_ip, self.port),
                self.timeout,
                source_address=self.source_address,
                socket_options=self.socket_options,
            )
        except TimeoutError as exc:
            from urllib3.exceptions import ConnectTimeoutError

            raise ConnectTimeoutError(
                self,
                f"Connection to {self.host} timed out.",
            ) from exc
        except OSError as exc:
            from urllib3.exceptions import NewConnectionError

            raise NewConnectionError(
                self,
                f"Failed to connect to validated IP {self._pinned_ip}: {exc}",
            ) from exc

class _PinnedHTTPConnection(_PinnedConnectionMixin, HTTPConnection):
    pass

class _PinnedHTTPSConnection(_PinnedConnectionMixin, HTTPSConnection):
    pass

class _PinnedHTTPConnectionPool(HTTPConnectionPool):
    ConnectionCls = _PinnedHTTPConnection

class _PinnedHTTPSConnectionPool(HTTPSConnectionPool):
    ConnectionCls = _PinnedHTTPSConnection

class _PinnedIPAdapter(HTTPAdapter):
    def __init__(self):
        super().__init__(max_retries=0)
        self._active_pool = None

    def get_connection_with_tls_context(
        self, request, verify, proxies=None, cert=None
    ):
        if verify is False:
            raise SSLError("TLS certificate verification cannot be disabled.")

        if cert is not None:
            raise SSLError("Client certificates are not supported.")

        if verify is True:
            ca_kwargs = {"ca_certs": requests.certs.where()}
        elif isinstance(verify, str):
            if not os.path.exists(verify):
                raise SSLError(
                    f"CA bundle path does not exist: {verify}"
                )

            ca_kwargs = (
                {"ca_cert_dir": verify}
                if os.path.isdir(verify)
                else {"ca_certs": verify}
            )
        else:
            raise SSLError("Invalid TLS verification configuration.")

        if select_proxy(request.url, proxies):
            raise InvalidURL("Proxies are not permitted for webhook delivery.")

        try:
            parsed = urlsplit(request.url)
            scheme = parsed.scheme.lower()
            hostname = parsed.hostname
            port = parsed.port or (443 if scheme == "https" else 80)
        except ValueError as exc:
            raise InvalidURL("Invalid webhook URL.") from exc

        if scheme not in ("http", "https") or not hostname:
            raise InvalidURL("Only valid HTTP and HTTPS URLs are supported.")

        if parsed.username is not None or parsed.password is not None:
            raise InvalidURL("Webhook URLs must not contain embedded credentials.")

        try:
            literal_ip = ipaddress.ip_address(hostname)
        except ValueError:
            literal_ip = None

        if literal_ip is not None:
            answers = [(None, None, None, None, (str(literal_ip), port))]
        else:
            try:
                answers = socket.getaddrinfo(
                    hostname,
                    port,
                    type=socket.SOCK_STREAM,
                )
            except socket.gaierror as exc:
                raise ConnectionError(
                    f"Webhook hostname could not be resolved: {hostname}"
                ) from exc

        validated_ips = []

        for answer in answers:
            try:
                address = ipaddress.ip_address(answer[4][0])
            except (ValueError, IndexError, TypeError) as exc:
                raise ConnectionError(
                    "DNS returned an invalid IP address."
                ) from exc

            if not address.is_global:
                raise ConnectionError(
                    f"Webhook destination resolves to a non-public IP: {address}"
                )

            normalized = str(address)

            if normalized not in validated_ips:
                validated_ips.append(normalized)

        if not validated_ips:
            raise ConnectionError(
                "Webhook hostname has no valid public IP."
            )

        pinned_ip = validated_ips[0]

        if scheme == "https":
            pool = _PinnedHTTPSConnectionPool(
                host=hostname,
                port=port,
                pinned_ip=pinned_ip,
                assert_hostname=hostname,
                cert_reqs="CERT_REQUIRED",
                maxsize=1,
                block=True,
                **ca_kwargs,
            )
        else:
            pool = _PinnedHTTPConnectionPool(
                host=hostname,
                port=port,
                pinned_ip=pinned_ip,
                maxsize=1,
                block=True,
            )

        self._active_pool = pool
        return pool

    def close(self):
        if self._active_pool is not None:
            self._active_pool.close()
            self._active_pool = None

        super().close()

def safe_post(url, *, json, headers, timeout=5):
    """POST to a public webhook destination using a DNS-pinned connection."""

    with requests.Session() as session:
        session.trust_env = False

        adapter = _PinnedIPAdapter()

        session.mount("http://", adapter)
        session.mount("https://", adapter)

        return session.post(
            url,
            json=json,
            headers=headers,
            timeout=timeout,
            allow_redirects=False,
        )