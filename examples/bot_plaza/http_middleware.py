# -*- coding: utf-8 -*-
"""Inject X-User-ID from a plaza login token."""
from __future__ import annotations

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

from .store import PlazaStore

_PUBLIC_PREFIXES = (
    "/bot-plaza/auth/login",
    "/bot-plaza/auth/register",
    "/docs",
    "/openapi.json",
    "/redoc",
)


class BotAuthMiddleware(BaseHTTPMiddleware):
    """Validate plaza tokens and write the existing identity header."""

    def __init__(self, app, store: PlazaStore) -> None:  # noqa: ANN001
        super().__init__(app)
        self._store = store

    async def dispatch(self, request: Request, call_next) -> Response:  # noqa: ANN001
        path = request.url.path
        if path.startswith(_PUBLIC_PREFIXES) or request.method == "OPTIONS":
            return await call_next(request)

        token = _read_token(request)
        if token:
            user = self._store.user_by_token(token)
            if user:
                _set_user_header(request, user["id"])
        return await call_next(request)


def _read_token(request: Request) -> str:
    auth = request.headers.get("authorization") or ""
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return request.headers.get("x-bot-token") or ""


def _set_user_header(request: Request, user_id: str) -> None:
    headers = [
        (key, value)
        for key, value in request.scope.get("headers", [])
        if key.lower() != b"x-user-id"
    ]
    headers.append((b"x-user-id", user_id.encode("utf-8")))
    request.scope["headers"] = headers
