"""Interactive sign-in outside the MCP protocol. Password never enters arguments."""

import argparse
import getpass
import os
from pathlib import Path

import httpx

from .session import gateway_origin, save_session, load_session


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gateway", default="http://127.0.0.1:4200")
    parser.add_argument("--session-file", type=Path, required=True)
    parser.add_argument("--compose-gateway", action="store_true",
                        help="allow only the fixed internal http://api-gateway:3000 origin")
    parser.add_argument("--compose-gateway-port", type=int,
                        default=int(os.environ.get("DEVKNOWLEDGE_COMPOSE_GATEWAY_PORT", "3000")),
                        help="internal Gateway port supplied by Compose")
    parser.add_argument("--logout", action="store_true")
    args = parser.parse_args()
    origin = gateway_origin(args.gateway, allow_compose_gateway=args.compose_gateway,
                            compose_gateway_port=args.compose_gateway_port)
    with httpx.Client(base_url=origin, trust_env=False, follow_redirects=False, timeout=10) as client:
        if args.logout:
            token = load_session(args.session_file, origin, allow_compose_gateway=args.compose_gateway,
                                 compose_gateway_port=args.compose_gateway_port)
            response = client.post("/api/v1/auth/logout", headers={"Cookie": "dk_session=" + token})
            if response.status_code != 204:
                raise SystemExit("Logout failed; session file retained")
            args.session_file.unlink()
            print("Session revoked and local credential removed.")
            return
        if args.session_file.exists():
            raise SystemExit("Session file exists; log out first or choose a new file")
        username = input("DevKnowledge username: ").strip()
        password = getpass.getpass("Password: ")
        response = client.post("/api/v1/auth/login", json={"username": username, "password": password})
        password = ""
        if response.status_code != 200:
            raise SystemExit(f"Sign-in refused ({response.status_code})")
        token = client.cookies.get("dk_session")
        try:
            me = client.get("/api/v1/auth/me")
            if me.status_code != 200 or "knowledge.read" not in me.json().get("permissions", []):
                raise ValueError("Knowledge read permission required")
            save_session(args.session_file, origin, token or "", allow_compose_gateway=args.compose_gateway,
                         compose_gateway_port=args.compose_gateway_port)
        except Exception:
            client.post("/api/v1/auth/logout")
            raise SystemExit("Session could not be saved; login revoked") from None
        print("Session saved locally. Expiry and revocation remain controlled by DevKnowledge.")


if __name__ == "__main__":
    main()
