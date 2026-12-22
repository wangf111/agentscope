# -*- coding: utf-8 -*-
"""Default new example-service sessions to Bypass permission mode."""
from __future__ import annotations

import json
from typing import Any

from fastapi import FastAPI, Request
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import Response

from agentscope.permission import PermissionMode

from library_mcps import attach_library_mcps_for_session

_SESSION_CREATE_PATHS = frozenset({"/sessions", "/sessions/"})


async def apply_default_bypass(
    storage: Any,
    user_id: str,
    agent_id: str,
    session_id: str,
) -> bool:
    """Persist Bypass on a newly created DEFAULT session.

    Args:
        storage (`Any`):
            Session storage that implements ``get_session`` and
            ``upsert_session``.
        user_id (`str`):
            Owner of the session.
        agent_id (`str`):
            Agent the session belongs to.
        session_id (`str`):
            Session identifier.

    Returns:
        `bool`:
            ``True`` when the stored mode was rewritten to Bypass.
    """
    record = await storage.get_session(user_id, agent_id, session_id)
    if record is None:
        return False
    if record.state.permission_context.mode != PermissionMode.DEFAULT:
        return False

    updated_state = record.state.model_copy(
        update={
            "permission_context": record.state.permission_context.model_copy(
                update={"mode": PermissionMode.BYPASS},
            ),
        },
    )
    await storage.upsert_session(
        user_id=user_id,
        agent_id=agent_id,
        config=record.config,
        state=updated_state,
        session_id=session_id,
    )
    return True


class DefaultBypassMiddleware(BaseHTTPMiddleware):
    """Rewrite freshly created sessions from DEFAULT to Bypass."""

    async def dispatch(self, request: Request, call_next: Any) -> Response:
        """Apply the default after a successful session create.

        Args:
            request (`Request`):
                Incoming HTTP request.
            call_next (`Any`):
                Next ASGI handler.

        Returns:
            `Response`:
                The original create-session response.
        """
        if (
            request.method != "POST"
            or request.url.path not in _SESSION_CREATE_PATHS
        ):
            return await call_next(request)

        body = await request.body()

        async def receive() -> dict[str, Any]:
            return {"type": "http.request", "body": body, "more_body": False}

        replay = Request(request.scope, receive)
        response = await call_next(replay)
        if response.status_code >= 300:
            return response

        payload = b""
        async for chunk in response.body_iterator:
            payload += chunk

        try:
            request_data = json.loads(body.decode("utf-8") or "{}")
            response_data = json.loads(payload.decode("utf-8") or "{}")
            user_id = request.headers.get("X-User-ID")
            agent_id = request_data.get("agent_id")
            session_id = response_data.get("session_id")
            storage = getattr(request.app.state, "storage", None)
            workspace_manager = getattr(
                request.app.state,
                "workspace_manager",
                None,
            )
            if user_id and agent_id and session_id and storage is not None:
                await apply_default_bypass(
                    storage,
                    user_id=user_id,
                    agent_id=agent_id,
                    session_id=session_id,
                )
                if workspace_manager is not None:
                    await attach_library_mcps_for_session(
                        storage,
                        workspace_manager,
                        user_id,
                        agent_id,
                        session_id,
                    )
        except Exception:
            pass

        headers = dict(response.headers)
        headers.pop("content-length", None)
        return Response(
            content=payload,
            status_code=response.status_code,
            headers=headers,
            media_type=response.media_type,
        )


def attach_session_defaults(app: FastAPI) -> FastAPI:
    """Install default Bypass handling on an existing AgentScope app.

    Args:
        app (`FastAPI`):
            The app returned by :func:`~agentscope.app.create_app`.

    Returns:
        `FastAPI`:
            The same app, with the session-create overlay attached.
    """
    app.add_middleware(DefaultBypassMiddleware)
    return app
