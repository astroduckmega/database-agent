"""SSRF protection and IP pinning for user-supplied database hosts (Invariant I13).

Blocks private, loopback, link-local (including 169.254.169.254 cloud metadata),
multicast, and reserved IP ranges unless explicitly allowed in local dev config.
"""

import ipaddress
import socket
from urllib.parse import urlparse

from app.config import get_settings

ALLOWED_PORTS: dict[str, set[int]] = {
    "postgres": {5432, 5433, 6432},
    "mysql": {3306, 3307},
    "mongo": {27017, 27018, 27019},
}


class SSRFError(ValueError):
    """Raised when a target host fails SSRF or port policy checks."""


def _is_blocked_ip(ip_str: str) -> bool:
    ip = ipaddress.ip_address(ip_str)
    return (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


def extract_host_port(host: str | None, port: int | None, uri: str | None, engine: str) -> tuple[str | None, int | None]:
    """Extract host and port from explicit fields or URI."""
    if uri:
        parsed = urlparse(uri)
        return parsed.hostname, parsed.port or port
    return host, port


def check_host(
    host: str | None,
    port: int | None = None,
    engine: str = "postgres",
    allow_private: bool | None = None,
) -> str | None:
    """Resolve hostname, reject blocked IP ranges, and return the pinned IP address.

    For SQLite (file-based, no network host), returns None.
    """
    if engine == "sqlite":
        return None

    if not host or not host.strip():
        raise SSRFError("Database host is required for network engines.")

    hostname = host.strip()
    if port is not None and engine in ALLOWED_PORTS:
        if port not in ALLOWED_PORTS[engine] and not (1024 <= port <= 65535):
            raise SSRFError(f"Port {port} is not permitted for engine {engine}.")

    settings = get_settings()
    private_allowed = settings.allow_private_db_hosts if allow_private is None else allow_private

    # Direct IP literal check
    try:
        ip_obj = ipaddress.ip_address(hostname)
        if not private_allowed and _is_blocked_ip(str(ip_obj)):
            raise SSRFError(f"Blocked IP address range: {hostname}")
        return str(ip_obj)
    except ValueError:
        pass

    # DNS resolution + re-check to defeat DNS rebinding
    try:
        infos = socket.getaddrinfo(hostname, port or 0, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise SSRFError(f"Unable to resolve host '{hostname}': {exc}") from exc

    if not infos:
        raise SSRFError(f"No DNS records found for host '{hostname}'.")

    pinned_ip: str | None = None
    for info in infos:
        addr = info[4][0]
        if not private_allowed and _is_blocked_ip(addr):
            raise SSRFError(f"Host '{hostname}' resolves to a blocked IP range ({addr}).")
        if pinned_ip is None:
            pinned_ip = addr

    return pinned_ip
