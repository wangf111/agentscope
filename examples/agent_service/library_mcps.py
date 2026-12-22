# -*- coding: utf-8 -*-
"""Attach MCP-center connectors to every example-service session."""
from __future__ import annotations

from typing import Any, Awaitable, Callable

from agentscope.mcp import MCPClient
from agentscope.middleware import MiddlewareBase
from agentscope.workspace import WorkspaceBase

MiddlewareFactory = Callable[..., Awaitable[list[MiddlewareBase]]]


def _copy_client(client: Any) -> Any:
    """Return an independent MCP client config for one session.

    Args:
        client (`Any`):
            The library MCP client.

    Returns:
        `Any`:
            A copied client when the object is a real ``MCPClient``,
            otherwise the original object.
    """
    dump = getattr(client, "model_dump", None)
    if not callable(dump):
        return client
    try:
        return MCPClient.model_validate(dump(mode="json"))
    except Exception:
        return client


async def ensure_library_mcps(
    storage: Any,
    workspace: WorkspaceBase,
    user_id: str,
    agent_id: str,
    session_id: str,
) -> list[str]:
    """Attach every enabled library MCP that the session does not have.

    Args:
        storage (`Any`):
            Storage that implements ``list_mcps(user_id)``.
        workspace (`WorkspaceBase`):
            Session workspace that owns the live MCP clients.
        user_id (`str`):
            Owner of the library records.
        agent_id (`str`):
            Agent id.
        session_id (`str`):
            Session id.

    Returns:
        `list[str]`:
            Names of MCPs newly attached to the session.
    """
    present = {
        client.name
        for client in await workspace.list_mcps(
            agent_id=agent_id,
            session_id=session_id,
        )
    }
    added: list[str] = []
    for record in await storage.list_mcps(user_id):
        if not getattr(record, "enabled", True):
            continue
        client = getattr(record, "client", None)
        name = getattr(client, "name", None)
        if not name or name in present:
            continue
        try:
            await workspace.add_mcp(
                _copy_client(client),
                agent_id=agent_id,
                session_id=session_id,
            )
        except Exception:
            continue
        present.add(name)
        added.append(name)
    return added


async def attach_library_mcps_for_session(
    storage: Any,
    workspace_manager: Any,
    user_id: str,
    agent_id: str,
    session_id: str,
) -> list[str]:
    """Resolve a session workspace and attach library MCPs.

    Args:
        storage (`Any`):
            Session and MCP library storage.
        workspace_manager (`Any`):
            Workspace manager used to resolve the session workspace.
        user_id (`str`):
            Owner of the session.
        agent_id (`str`):
            Agent id.
        session_id (`str`):
            Session id.

    Returns:
        `list[str]`:
            Names of MCPs newly attached to the session.
    """
    record = await storage.get_session(user_id, agent_id, session_id)
    if record is None:
        return []
    workspace = await workspace_manager.get_workspace(
        user_id,
        agent_id,
        session_id,
        record.config.workspace_id,
    )
    return await ensure_library_mcps(
        storage,
        workspace,
        user_id,
        agent_id,
        session_id,
    )


def build_library_mcp_middleware_factory(
    storage: Any,
    inner: MiddlewareFactory | None = None,
) -> MiddlewareFactory:
    """Attach library MCPs whenever an agent is assembled.

    Args:
        storage (`Any`):
            Storage that implements ``list_mcps(user_id)``.
        inner (`MiddlewareFactory | None`, optional):
            The original ``extra_agent_middlewares`` factory.

    Returns:
        `MiddlewareFactory`:
            A factory that equips the session, then returns inner
            middleware.
    """

    async def factory(
        user_id: str,
        agent_id: str,
        session_id: str,
        workspace: WorkspaceBase | None = None,
    ) -> list[MiddlewareBase]:
        if workspace is not None:
            await ensure_library_mcps(
                storage,
                workspace,
                user_id,
                agent_id,
                session_id,
            )
        middlewares: list[MiddlewareBase] = []
        if inner is not None:
            try:
                produced = inner(user_id, agent_id, session_id, workspace)
            except TypeError:
                produced = inner(user_id, agent_id, session_id)
            middlewares.extend(await produced)
        return middlewares

    return factory
