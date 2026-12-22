# -*- coding: utf-8 -*-
"""Agent middleware that adapts MCP Apps to the existing chat loop."""
from __future__ import annotations

from typing import Any, AsyncGenerator, Awaitable, Callable

from agentscope.middleware import MiddlewareBase
from agentscope.tool import ToolChunk, ToolResponse
from agentscope.workspace import WorkspaceBase

from .catalog import (
    MCP_APP_METADATA_KEY,
    agentscope_tool_name,
    is_model_visible_tool,
    parse_agentscope_mcp_tool_name,
    tool_ui_binding,
)
from .mcp_io import discover_raw_tools, list_session_mcps

_SYSTEM_PROMPT_APPENDIX = """
## MCP Apps
Some MCP tools return an interactive UI. After such a tool succeeds, the
host renders the form. Summarize the outcome; do not claim a page opened
unless the tool actually succeeded. Never invent identity or form fields.
App-only tools are invoked by the UI, not by you.
""".strip()


class McpAppsMiddleware(MiddlewareBase):
    """Hide app-only MCP tools and tag UI tool results for the host."""

    def __init__(
        self,
        workspace: WorkspaceBase,
        agent_id: str,
        session_id: str,
    ) -> None:
        """Create middleware bound to one session workspace.

        Args:
            workspace (`WorkspaceBase`):
                The session workspace that owns the MCP clients.
            agent_id (`str`):
                The agent id.
            session_id (`str`):
                The session id.
        """
        self._workspace = workspace
        self._agent_id = agent_id
        self._session_id = session_id

    async def _catalog(self) -> tuple[list[str], dict[str, Any], set[str]]:
        """Return MCP names, tools by AgentScope name, and hidden names."""
        clients = await list_session_mcps(
            self._workspace,
            self._agent_id,
            self._session_id,
        )
        mcp_names = [client.name for client in clients]
        tools: dict[str, Any] = {}
        hidden: set[str] = set()
        for client in clients:
            try:
                raw_tools = await discover_raw_tools(client)
            except Exception:
                continue
            for tool in raw_tools:
                original = getattr(tool, "name", None)
                if not original:
                    continue
                as_name = agentscope_tool_name(client.name, original)
                tools[as_name] = tool
                if not is_model_visible_tool(tool):
                    hidden.add(as_name)
        return mcp_names, tools, hidden

    async def on_system_prompt(
        self,
        agent: Any,
        current_prompt: str,
    ) -> str:
        """Append MCP Apps instructions to the system prompt."""
        del agent
        if _SYSTEM_PROMPT_APPENDIX in current_prompt:
            return current_prompt
        return f"{current_prompt.rstrip()}\n\n{_SYSTEM_PROMPT_APPENDIX}"

    async def on_model_call(
        self,
        agent: Any,
        input_kwargs: dict,
        next_handler: Callable[
            ...,
            Awaitable[Any | AsyncGenerator[Any, None]],
        ],
    ) -> Any | AsyncGenerator[Any, None]:
        """Drop app-only MCP tools from the model tool list."""
        del agent
        tools = input_kwargs.get("tools")
        if tools:
            _, _, hidden = await self._catalog()
            if hidden:
                input_kwargs = {
                    **input_kwargs,
                    "tools": [
                        schema
                        for schema in tools
                        if schema.get("function", {}).get("name") not in hidden
                    ],
                }
        return await next_handler(**input_kwargs)

    async def on_acting(
        self,
        agent: Any,
        input_kwargs: dict,
        next_handler: Callable[..., AsyncGenerator],
    ) -> AsyncGenerator:
        """Attach MCP App metadata to UI tool results."""
        del agent
        tool_call = input_kwargs["tool_call"]
        mcp_names, tools, _ = await self._catalog()
        parsed = parse_agentscope_mcp_tool_name(tool_call.name, mcp_names)
        binding = None
        original_name = None
        mcp_name = None
        if parsed is not None:
            mcp_name, _ = parsed
            tool = tools.get(tool_call.name)
            if tool is not None:
                original_name = getattr(tool, "name", None)
                binding = tool_ui_binding(tool)

        async for item in next_handler(**input_kwargs):
            if (
                binding is not None
                and binding.resource_uri
                and isinstance(item, (ToolChunk, ToolResponse))
                and getattr(item, "is_last", True)
            ):
                item.metadata[MCP_APP_METADATA_KEY] = {
                    "mcp_name": mcp_name,
                    "tool_name": original_name,
                    "resource_uri": binding.resource_uri,
                    "tool_call_id": tool_call.id,
                    "arguments": tool_call.input,
                }
            yield item
