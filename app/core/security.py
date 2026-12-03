"""Security controls: URL validation, SSRF protection, upload checks, and secret masking."""

import ipaddress
from pathlib import Path
import re
import socket
from typing import Any
from urllib.parse import urlparse, urlunparse

_ALLOWED_SCHEMES = frozenset({"http", "https"})
_BLOCKED_HOSTNAMES = frozenset(
    {
        "localhost",
        "localhost.localdomain",
        "metadata.google.internal",
        "169.254.169.254",
    }
)
_SENSITIVE_KEYS = re.compile(
    r"(password|passwd|secret|token|api[_-]?key|authorization|bearer)",
    re.IGNORECASE,
)


class URLValidationError(ValueError):
    """Raised when a URL fails format or SSRF safety validation."""


class FileValidationError(ValueError):
    """Raised when an uploaded file fails extension, name, or size validation."""


def _is_blocked_ip(ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """Return True if an IP address is private, loopback, link-local, or non-routable."""
    return (
        ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_multicast
        or ip_obj.is_reserved
        or ip_obj.is_unspecified
    )


def _check_resolved_ips(hostname: str) -> None:
    """Resolve hostname via DNS and ensure all returned IPs are public/routable."""
    try:
        addr_info = socket.getaddrinfo(hostname, None, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise URLValidationError(f"DNS resolution failed for host '{hostname}': {exc}") from exc

    if not addr_info:
        raise URLValidationError(f"DNS resolution returned no addresses for host '{hostname}'")

    for entry in addr_info:
        ip_str = entry[4][0]
        # Strip IPv6 zone identifier if present (e.g. fe80::1%eth0)
        ip_str = ip_str.split("%", 1)[0]
        try:
            ip_obj = ipaddress.ip_address(ip_str)
        except ValueError as exc:
            raise URLValidationError(f"Invalid resolved IP '{ip_str}' for '{hostname}'") from exc
        if _is_blocked_ip(ip_obj):
            raise URLValidationError(
                f"Blocked SSRF target: host '{hostname}' resolved to non-public IP {ip_obj}"
            )


def validate_external_url(
    url: str,
    *,
    allow_private_networks: bool = False,
    resolve_dns: bool = True,
) -> str:
    """Validate HTTP(S) URL syntax and protect against SSRF / private network access."""
    if not url or not isinstance(url, str):
        raise URLValidationError("URL must be a non-empty string")

    cleaned = url.strip()
    parsed = urlparse(cleaned)

    if parsed.scheme.lower() not in _ALLOWED_SCHEMES:
        raise URLValidationError(f"Unsupported URL scheme '{parsed.scheme}'; only http/https allowed")

    if parsed.username or parsed.password:
        raise URLValidationError("URLs containing embedded credentials are not permitted")

    hostname = parsed.hostname
    if not hostname:
        raise URLValidationError("URL must include a valid hostname")

    hostname_lower = hostname.lower().rstrip(".")

    if not allow_private_networks:
        if hostname_lower in _BLOCKED_HOSTNAMES or hostname_lower.endswith(".local"):
            raise URLValidationError(f"Blocked internal/metadata hostname '{hostname}'")

        try:
            ip_obj = ipaddress.ip_address(hostname_lower)
        except ValueError:
            if resolve_dns:
                _check_resolved_ips(hostname_lower)
        else:
            if _is_blocked_ip(ip_obj):
                raise URLValidationError(f"Blocked non-public IP address '{ip_obj}'")

    normalized = parsed._replace(
        scheme=parsed.scheme.lower(),
        netloc=parsed.netloc,
    )
    return urlunparse(normalized)


def validate_upload_file(
    filename: str | None,
    size_bytes: int,
    *,
    max_size_bytes: int,
    allowed_extensions: set[str],
) -> str:
    """Validate uploaded filename, extension, and size, returning sanitized basename."""
    if not filename or not filename.strip():
        raise FileValidationError("Uploaded file must have a non-empty filename")

    safe_name = Path(filename).name.strip()
    if not safe_name or safe_name in {".", ".."}:
        raise FileValidationError("Invalid upload filename")

    ext = Path(safe_name).suffix.lower()
    if ext not in allowed_extensions:
        allowed = ", ".join(sorted(allowed_extensions))
        raise FileValidationError(f"Unsupported file extension '{ext}'. Allowed: {allowed}")

    if size_bytes <= 0:
        raise FileValidationError("Uploaded file must not be empty")

    if size_bytes > max_size_bytes:
        raise FileValidationError(
            f"Uploaded file size ({size_bytes} bytes) exceeds limit ({max_size_bytes} bytes)"
        )

    return safe_name


def mask_sensitive_data(payload: Any) -> Any:
    """Recursively mask sensitive dictionary keys before logging or serialization."""
    if isinstance(payload, dict):
        masked: dict[str, Any] = {}
        for k, v in payload.items():
            if _SENSITIVE_KEYS.search(str(k)):
                masked[k] = "***REDACTED***"
            else:
                masked[k] = mask_sensitive_data(v)
        return masked
    if isinstance(payload, list):
        return [mask_sensitive_data(item) for item in payload]
    return payload
