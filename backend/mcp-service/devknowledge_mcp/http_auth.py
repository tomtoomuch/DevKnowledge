"""HTTP boundary: authenticate every MCP request using the existing Gateway."""

import json
import logging

from starlette.datastructures import Headers
from starlette.responses import JSONResponse

from .gateway import GatewayError
from .session import session_cookie


class SessionMiddleware:
    def __init__(self, app, gateway):
        self.app = app
        self.gateway = gateway

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        cookie = session_cookie(Headers(scope=scope).getlist("cookie"))
        principal = None
        status = 200
        try:
            if cookie is None:
                raise GatewayError(401)
            principal = await self.gateway.authorize(cookie)
        except GatewayError as exc:
            status = exc.status if exc.status in (401, 403) else 503
        logging.getLogger("devknowledge.mcp.audit").info(json.dumps({
            "event": "mcp_http_auth", "status": status,
            "user_id": principal["user_id"] if principal else None,
        }))
        if status != 200:
            detail = {401: "Authentication required", 403: "Knowledge access denied",
                      503: "Identity unavailable"}[status]
            return await JSONResponse({"detail": detail}, status_code=status,
                                      headers={"Cache-Control": "no-store"})(scope, receive, send)
        # No global identity, no session cache. The tool reads the actual
        # request's cookie via FastMCP and the REST Gateway rechecks each call.
        async def send_no_store(message):
            if message["type"] == "http.response.start":
                headers = [(key, value) for key, value in message.get("headers", [])
                           if key.lower() != b"cache-control"]
                message = {**message, "headers": [*headers, (b"cache-control", b"no-store")]}
            await send(message)

        await self.app(scope, receive, send_no_store)
