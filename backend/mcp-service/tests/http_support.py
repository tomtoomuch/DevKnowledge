"""Run the actual HTTP service on an ephemeral loopback socket for recipes."""

import asyncio
from contextlib import asynccontextmanager
import socket

import uvicorn


@asynccontextmanager
async def running_http(app):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(app, lifespan="on", access_log=False,
                                               proxy_headers=False, log_level="warning"))
        task = asyncio.create_task(server.serve(sockets=[listener]))
        try:
            async with asyncio.timeout(10):
                while not server.started:
                    if task.done():
                        await task
                        raise RuntimeError("MCP HTTP server stopped before startup")
                    await asyncio.sleep(0.01)
            yield f"http://127.0.0.1:{port}/mcp"
        finally:
            server.should_exit = True
            try:
                await asyncio.wait_for(task, 10)
            except TimeoutError:
                task.cancel()
                raise
