# -*- coding: utf-8 -*-
"""Attach the MCP Apps overlay to an AgentScope example service."""
from __future__ import annotations

from typing import Any, Awaitable, Callable

from fastapi import FastAPI

from agentscope.middleware import MiddlewareBase
from agentscope.workspace import WorkspaceBase

from .middleware import McpAppsMiddleware
from .router import mcp_apps_router

MiddlewareFactory = Callable[..., Awaitable[list[MiddlewareBase]]]


def attach_mcp_apps(app: FastAPI) -> FastAPI:
    """Register MCP Apps routes on an existing AgentScope app.

    Args:
        app (`FastAPI`):
            The app returned by :func:`~agentscope.app.create_app`.

    Returns:
        `FastAPI`:
            The same app, with overlay routes mounted.
    """
    app.include_router(mcp_apps_router)
    return app


def build_mcp_apps_middleware_factory(
    inner: MiddlewareFactory | None = None,
) -> MiddlewareFactory:
    """Wrap an existing middleware factory with MCP Apps middleware.

    Args:
        inner (`MiddlewareFactory | None`, optional):
            The original ``extra_agent_middlewares`` factory.

    Returns:
        `MiddlewareFactory`:
            A factory that keeps existing middleware and appends the
            MCP Apps adapter.
    """

    async def factory(
        user_id: str,
        agent_id: str,
        session_id: str,
        workspace: WorkspaceBase | None = None,
    ) -> list[MiddlewareBase]:
        middlewares: list[MiddlewareBase] = []
        if inner is not None:
            try:
                produced = inner(user_id, agent_id, session_id, workspace)
            except TypeError:
                produced = inner(user_id, agent_id, session_id)
            middlewares.extend(await produced)
        if workspace is not None:
            middlewares.append(
                McpAppsMiddleware(workspace, agent_id, session_id),
            )
        return middlewares

    return factory
