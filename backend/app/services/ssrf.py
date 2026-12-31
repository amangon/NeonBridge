import ipaddress
import socket
from dataclasses import dataclass
from urllib.parse import parse_qs, urlencode, urlparse, urlunparse

from app.core.config import settings

ALLOWED_SCHEMES = {"postgres", "postgresql"}
BLOCKED_HOSTNAMES = {
    "localhost",
    "metadata.google.internal",
    "metadata.goog",
    "169.254.169.254",
    "100.100.100.200",
    "kubernetes.default",
    "kubernetes.default.svc",
}


class ConnectionValidationError(ValueError):
    """Raised when a PostgreSQL connection string is invalid or blocked by SSRF policy."""


@dataclass(frozen=True)
class ParsedConnectionInfo:
    normalized_uri: str
    host_display: str
    port_display: int
    database_name: str
    ssl_mode: str


def _is_forbidden_ip(ip_str: str) -> bool:
    ip = ipaddress.ip_address(ip_str)
    return (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


def validate_and_parse_postgres_uri(
    raw_uri: str,
    *,
    allow_private: bool | None = None,
    require_ssl: bool | None = None,
    resolve_dns: bool = False,
) -> ParsedConnectionInfo:
    if not raw_uri or not isinstance(raw_uri, str):
        raise ConnectionValidationError("Connection string is required.")

    cleaned = raw_uri.strip()
    if any(ord(ch) < 32 for ch in cleaned):
        raise ConnectionValidationError("Connection string contains invalid control characters.")

    parsed = urlparse(cleaned)
    if parsed.scheme.lower() not in ALLOWED_SCHEMES:
        raise ConnectionValidationError(
            "Invalid scheme. Only postgresql:// or postgres:// connection strings are supported."
        )

    host = (parsed.hostname or "").strip().lower()
    if not host:
        raise ConnectionValidationError("Connection string must include a valid hostname.")

    port = parsed.port or 5432
    if port < 1 or port > 65535:
        raise ConnectionValidationError("Connection port must be between 1 and 65535.")

    db_name = parsed.path.lstrip("/")
    if not db_name:
        raise ConnectionValidationError("Connection string must include a database name.")

    if not parsed.username:
        raise ConnectionValidationError("Connection string must include a database username.")

    use_allow_private = settings.ALLOW_PRIVATE_DB_HOSTS if allow_private is None else allow_private
    use_require_ssl = settings.REQUIRE_SSL_MODE if require_ssl is None else require_ssl

    if not use_allow_private:
        if host in BLOCKED_HOSTNAMES or host.endswith(".internal") or host.endswith(".local"):
            raise ConnectionValidationError(
                f"Connection host '{host}' is blocked by security policy (private/metadata host)."
            )
        # Direct IP literal check
        is_ip_literal = False
        try:
            ip_obj = ipaddress.ip_address(host)
            is_ip_literal = True
        except ValueError:
            ip_obj = None

        if is_ip_literal and ip_obj is not None:
            if _is_forbidden_ip(str(ip_obj)):
                raise ConnectionValidationError(
                    "Connections to private, loopback, link-local, or reserved IP addresses are not allowed."
                )
        elif resolve_dns:
            try:
                addr_infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
                for info in addr_infos:
                    ip_candidate = info[4][0]
                    if _is_forbidden_ip(ip_candidate):
                        raise ConnectionValidationError(
                            f"Host '{host}' resolves to a restricted IP address."
                        )
            except socket.gaierror as exc:
                raise ConnectionValidationError(f"Could not resolve hostname '{host}'.") from exc

    query_params = parse_qs(parsed.query, keep_blank_values=False)
    ssl_mode = (query_params.get("sslmode", [""])[0] or "").lower()

    if use_require_ssl:
        if ssl_mode in {"disable", "allow", "prefer"}:
            raise ConnectionValidationError(
                "Insecure sslmode is not allowed. Use sslmode=require (recommended for Neon PostgreSQL)."
            )
        if not ssl_mode:
            ssl_mode = "require"
            query_params["sslmode"] = ["require"]
    else:
        if not ssl_mode:
            ssl_mode = "prefer"

    # Normalize scheme to postgresql:// and preserve query params
    new_query = urlencode(query_params, doseq=True)
    normalized = urlunparse(("postgresql", parsed.netloc, parsed.path, parsed.params, new_query, ""))

    return ParsedConnectionInfo(
        normalized_uri=normalized,
        host_display=host,
        port_display=port,
        database_name=db_name[:128],
        ssl_mode=ssl_mode[:32],
    )
