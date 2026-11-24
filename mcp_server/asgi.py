"""ASGI entry point for the LoopCasts MCP server (streamable HTTP transport).

Usage:
  uvicorn mcp_server.asgi:app --host 0.0.0.0 --port 8001

Environment variables:
  MCP_API_KEY       Bearer token clients must supply.  Required in production.
  MCP_PUBLIC_HOST   The public hostname (e.g. loopcasts.onrender.com).
                    Set this so the DNS-rebinding protection allows your host.
  DEBUG             Set to 'false' in production; defaults to 'true'.

The server refuses to start if DEBUG=false and MCP_API_KEY is not set.
"""
import hmac
import os

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse

# Import the MCPServer instance (also runs django.setup()).
from mcp_server.server import mcp

try:
    from mcp.server.streamable_http import TransportSecuritySettings
except ImportError:
    TransportSecuritySettings = None


class BearerTokenMiddleware(BaseHTTPMiddleware):
    """Reject requests without a valid Authorization: Bearer <token> header."""

    def __init__(self, app, token: str):
        super().__init__(app)
        self._token = token

    async def dispatch(self, request: Request, call_next):
        auth = request.headers.get("Authorization", "")
        if not auth.startswith("Bearer "):
            return JSONResponse({"error": "Unauthorized"}, status_code=401)
        provided = auth[7:]
        # Constant-time comparison to prevent timing attacks.
        if not self._token or not hmac.compare_digest(provided, self._token):
            return JSONResponse({"error": "Unauthorized"}, status_code=401)
        return await call_next(request)


def _is_production() -> bool:
    raw = os.environ.get("DEBUG", "true").strip().lower()
    return raw not in ("1", "true", "yes", "on")


def create_app():
    """Create the Starlette ASGI application with optional bearer auth."""
    token = os.environ.get("MCP_API_KEY", "").strip()
    production = _is_production()

    if production and not token:
        raise RuntimeError(
            "MCP_API_KEY must be set in production (DEBUG=false). "
            "Add it to your hosting dashboard."
        )

    # DNS-rebinding protection: allow requests only to the declared public host.
    public_host = os.environ.get("MCP_PUBLIC_HOST", "").strip()
    if TransportSecuritySettings is not None and public_host:
        sec = TransportSecuritySettings(
            allowed_hosts=[public_host, f"{public_host}:443", "localhost", "127.0.0.1"],
            allowed_origins=[f"https://{public_host}", "http://localhost:8001"],
        )
    else:
        sec = None

    starlette_app = mcp.streamable_http_app(
        transport_security=sec,
    )

    if token:
        starlette_app.add_middleware(BearerTokenMiddleware, token=token)

    return starlette_app


app = create_app()
