# -*- coding: utf-8 -*-
"""MCP session helpers used by the Apps overlay.

AgentScope's public MCP client currently exposes tools only. The overlay
opens the same SDK client the core already uses, without changing SDK
code, so upstream merges stay limited to the example service.
"""
from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Any, AsyncIterator

from agentscope.mcp import MCPClient
from agentscope.workspace import WorkspaceBase

from .catalog import (
    agentscope_tool_name,
    is_app_callable_tool,
    parse_agentscope_mcp_tool_name,
    tool_ui_binding,
)


@asynccontextmanager
async def mcp_sdk_session(client: MCPClient) -> AsyncIterator[Any]:
    """Yield a connected MCP SDK client for one overlay operation.

    Args:
        client (`MCPClient`):
            The workspace MCP client.

    Yields:
        `Any`:
            The high-level MCP SDK client.
    """
    if client.is_stateful:
        if not client.is_connected:
            await client.connect()
        sdk = client._client  # pylint: disable=protected-access
        if sdk is None:
            raise RuntimeError(f"MCP '{client.name}' is not connected.")
        yield sdk
        return
    async with client._get_client_gen() as sdk:  # pylint: disable=protected-access
        yield sdk


async def list_session_mcps(
    workspace: WorkspaceBase,
    agent_id: str,
    session_id: str,
) -> list[MCPClient]:
    """Return MCP clients attached to one agent session."""
    return await workspace.list_mcps(agent_id=agent_id, session_id=session_id)


async def discover_raw_tools(client: MCPClient) -> list[Any]:
    """Return unfiltered MCP tool descriptors, including app-only tools."""
    discover = getattr(client, "_discover_tools", None)
    if callable(discover):
        return await discover()
    return await client.list_raw_tools()


async def find_mcp_client(
    workspace: WorkspaceBase,
    agent_id: str,
    session_id: str,
    mcp_name: str,
) -> MCPClient:
    """Return one MCP client by name.

    Raises:
        `KeyError`:
            If the MCP is not attached to the session.
    """
    for client in await list_session_mcps(workspace, agent_id, session_id):
        if client.name == mcp_name:
            return client
    raise KeyError(mcp_name)


async def resolve_tool(
    workspace: WorkspaceBase,
    agent_id: str,
    session_id: str,
    tool_name: str,
) -> dict[str, Any] | None:
    """Resolve an AgentScope MCP tool name to UI metadata.

    Args:
        workspace (`WorkspaceBase`):
            The session workspace.
        agent_id (`str`):
            Agent id.
        session_id (`str`):
            Session id.
        tool_name (`str`):
            Model-facing or original tool name.

    Returns:
        `dict[str, Any] | None`:
            Binding payload for the host UI, or ``None``.
    """
    clients = await list_session_mcps(workspace, agent_id, session_id)
    parsed = parse_agentscope_mcp_tool_name(
        tool_name,
        [client.name for client in clients],
    )
    if parsed is None:
        return None
    mcp_name, sanitized = parsed
    client = next(item for item in clients if item.name == mcp_name)
    for tool in await discover_raw_tools(client):
        original = getattr(tool, "name", None) or tool.get("name")
        if agentscope_tool_name(mcp_name, original) != tool_name and original != sanitized:
            continue
        binding = tool_ui_binding(tool)
        if binding is None or not binding.resource_uri:
            return None
        return {
            "mcp_name": mcp_name,
            "tool_name": original,
            "agentscope_name": agentscope_tool_name(mcp_name, original),
            "resource_uri": binding.resource_uri,
            "visibility": list(binding.visibility),
        }
    return None


async def read_ui_resource(
    client: MCPClient,
    resource_uri: str,
) -> dict[str, Any]:
    """Read a ``ui://`` resource from an MCP server.

    Returns:
        `dict[str, Any]`:
            ``html``, ``mime_type``, and ``meta``.
    """
    async with mcp_sdk_session(client) as sdk:
        result = await sdk.read_resource(resource_uri)
    contents = list(getattr(result, "contents", None) or [])
    if not contents:
        raise RuntimeError(f"MCP resource {resource_uri!r} is empty.")
    first = contents[0]
    html = getattr(first, "text", None)
    blob = getattr(first, "blob", None)
    if not html and blob:
        import base64

        html = base64.b64decode(blob).decode("utf-8")
    if not html:
        raise RuntimeError(f"MCP resource {resource_uri!r} has no HTML.")
    meta = getattr(first, "meta", None) or getattr(first, "_meta", None) or {}
    if hasattr(meta, "model_dump"):
        meta = meta.model_dump()
    mime = (
        getattr(first, "mime_type", None)
        or getattr(first, "mimeType", None)
        or "text/html;profile=mcp-app"
    )
    return {"html": html, "mime_type": mime, "meta": meta or {}}


_NULLABLE_PROTOCOL_KEYS = ("_meta", "annotations")


def _omit_null_protocol_fields(value: Any) -> Any:
    """Drop protocol fields whose value is ``None``.

    MCP Apps JSON-RPC schemas reject ``_meta: null`` and
    ``annotations: null``. Nested ``structuredContent`` business
    nulls are preserved.
    """
    if isinstance(value, list):
        return [_omit_null_protocol_fields(item) for item in value]
    if not isinstance(value, dict):
        return value
    cleaned: dict[str, Any] = {}
    for key, item in value.items():
        if key in _NULLABLE_PROTOCOL_KEYS and item is None:
            continue
        if key == "structuredContent":
            cleaned[key] = item
            continue
        cleaned[key] = _omit_null_protocol_fields(item)
    return cleaned


def serialize_tool_result(result: Any) -> dict[str, Any]:
    """Convert an MCP ``CallToolResult`` into JSON for the AppBridge."""
    if hasattr(result, "model_dump"):
        data = result.model_dump(mode="json", by_alias=True)
    elif isinstance(result, dict):
        data = dict(result)
    else:
        data = {"content": [{"type": "text", "text": str(result)}]}
    data = _omit_null_protocol_fields(data)
    if not isinstance(data, dict):
        data = {"content": [{"type": "text", "text": str(result)}]}
    data.setdefault("content", [])
    return data


async def call_app_tool(
    client: MCPClient,
    tool_name: str,
    arguments: dict[str, Any] | None,
) -> dict[str, Any]:
    """Call an App-visible tool and return the raw MCP result.

    Raises:
        `PermissionError`:
            If the tool is not callable by Apps.
        `KeyError`:
            If the tool does not exist.
    """
    tools = await discover_raw_tools(client)
    target = next(
        (
            tool
            for tool in tools
            if (getattr(tool, "name", None) or tool.get("name")) == tool_name
        ),
        None,
    )
    if target is None:
        raise KeyError(tool_name)
    if not is_app_callable_tool(target):
        raise PermissionError(tool_name)
    timeout = client.execution_timeout
    async with mcp_sdk_session(client) as sdk:
        result = await sdk.call_tool(
            tool_name,
            arguments=arguments or {},
            read_timeout_seconds=timeout,
        )
    return serialize_tool_result(result)


async def list_app_tools(client: MCPClient) -> list[dict[str, Any]]:
    """List tools an MCP App may call on this server."""
    items = []
    for tool in await discover_raw_tools(client):
        if not is_app_callable_tool(tool):
            continue
        data = tool.model_dump(mode="json") if hasattr(tool, "model_dump") else dict(tool)
        items.append(
            {
                "name": data.get("name"),
                "description": data.get("description"),
                "inputSchema": data.get("input_schema") or data.get("inputSchema"),
            },
        )
    return items
