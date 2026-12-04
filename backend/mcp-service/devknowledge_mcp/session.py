"""One local session file per MCP client; Windows DPAPI / owner-only POSIX file."""

import json
import os
from pathlib import Path
import re
import stat
from urllib.parse import urlsplit


def gateway_origin(value: str, *, allow_compose_gateway: bool = False, compose_gateway_port: int = 3000) -> str:
    parsed = urlsplit(value)
    is_loopback = parsed.scheme in {"http", "https"} and parsed.hostname in {"127.0.0.1", "::1"}
    is_compose_gateway = (allow_compose_gateway and parsed.scheme == "http"
                          and parsed.hostname == "api-gateway" and parsed.port == compose_gateway_port)
    if (not (is_loopback or is_compose_gateway) or parsed.username or parsed.password
            or parsed.path not in {"", "/"} or parsed.query or parsed.fragment or not parsed.port):
        raise ValueError("Gateway must be a loopback HTTP(S) origin with an explicit port, or the fixed Compose Gateway")
    return value.rstrip("/")


def save_session(path: Path, origin: str, token: str, *, allow_compose_gateway: bool = False,
                 compose_gateway_port: int = 3000) -> None:
    data = json.dumps({"gateway": gateway_origin(origin, allow_compose_gateway=allow_compose_gateway,
                                                  compose_gateway_port=compose_gateway_port), "token": token}).encode()
    if not re.fullmatch(r"[0-9a-f]{64}", token):
        raise ValueError("Invalid session")
    if os.name == "nt":
        import win32crypt
        data = b"DPAPI\n" + win32crypt.CryptProtectData(data, "DevKnowledge MCP", None, None, None, 1)
    else:
        data = b"LOCAL\n" + data
    # Refuse to overwrite an existing credential (including symlinks).
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(fd, "wb") as handle:
        handle.write(data)


def load_session(path: Path, origin: str, *, allow_compose_gateway: bool = False,
                 compose_gateway_port: int = 3000) -> str:
    try:
        if path.is_symlink() or path.stat().st_size > 16384:
            raise ValueError
        if os.name != "nt" and (path.stat().st_uid != os.getuid() or stat.S_IMODE(path.stat().st_mode) & 0o077):
            raise ValueError
        data = path.read_bytes()
        if os.name == "nt":
            import win32crypt
            if not data.startswith(b"DPAPI\n"):
                raise ValueError
            data = win32crypt.CryptUnprotectData(data[6:], None, None, None, 1)[1]
        else:
            if not data.startswith(b"LOCAL\n"):
                raise ValueError
            data = data[6:]
        payload = json.loads(data)
        if (payload["gateway"] != gateway_origin(origin, allow_compose_gateway=allow_compose_gateway,
                                                   compose_gateway_port=compose_gateway_port)
                or not re.fullmatch(r"[0-9a-f]{64}", payload["token"])):
            raise ValueError
        return payload["token"]
    except Exception:
        raise ValueError("Session file missing or invalid; run the local login command") from None
