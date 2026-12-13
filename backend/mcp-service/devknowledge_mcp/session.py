"""Session identity is extracted from the current HTTP request, never disk."""

import re
from urllib.parse import urlsplit


def gateway_origin(value: str) -> str:
    parsed = urlsplit(value)
    if (parsed.scheme not in {"http", "https"} or parsed.hostname not in {"127.0.0.1", "::1", "api-gateway"}
            or parsed.username or parsed.password or parsed.path not in {"", "/"}
            or parsed.query or parsed.fragment or not parsed.port):
        raise ValueError("Gateway must be the fixed Compose service or a loopback HTTP(S) origin with an explicit port")
    return value.rstrip("/")


def session_cookie(headers: list[str]) -> str | None:
    """Accept exactly one canonical DevKnowledge session, as the Gateway does."""
    found = [part.strip() for header in headers for part in header.split(";")
             if part.strip().startswith("dk_session=")]
    return found[0] if len(found) == 1 and re.fullmatch(r"dk_session=[0-9a-f]{64}", found[0]) else None


def current_session() -> str | None:
    # FastMCP obtains the actual request context; never use the MCP session ID
    # or parameters supplied by an LLM as the identity.
    from fastmcp.server.dependencies import get_http_request
    try:
        return session_cookie(get_http_request().headers.getlist("cookie"))
    except RuntimeError:
        return None
