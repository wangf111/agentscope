# -*- coding: utf-8 -*-
"""Parse MCP tool UI metadata and AgentScope tool names."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable, Mapping, Sequence

MCP_APP_METADATA_KEY = "mcp_app"
"""Key stored on :class:`~agentscope.message.ToolResultBlock.metadata`."""

_DEFAULT_VISIBILITY = ("model", "app")


@dataclass(frozen=True)
class ToolUiBinding:
    """UI metadata declared by an MCP tool."""

    resource_uri: str | None
    visibility: tuple[str, ...]


def agentscope_tool_name(mcp_name: str, tool_name: str) -> str:
    """Return the model-facing AgentScope name for an MCP tool.

    Args:
        mcp_name (`str`):
            The MCP client name.
        tool_name (`str`):
            The original MCP tool name.

    Returns:
        `str`:
            The sanitized ``mcp__{mcp}__{tool}`` name.
    """
    sanitized = "".join(
        ch if ch.isalnum() or ch in {"_", "-"} else "x" for ch in tool_name
    )
    return f"mcp__{mcp_name}__{sanitized}"


def parse_agentscope_mcp_tool_name(
    name: str,
    mcp_names: Sequence[str],
) -> tuple[str, str] | None:
    """Split an AgentScope MCP tool name into MCP name and tool name.

    MCP names may contain underscores, so matching prefers the longest
    registered MCP name.

    Args:
        name (`str`):
            The model-facing tool name.
        mcp_names (`Sequence[str]`):
            MCP client names currently attached to the session.

    Returns:
        `tuple[str, str] | None`:
            ``(mcp_name, sanitized_tool_name)``, or ``None`` if ``name``
            is not an MCP tool.
    """
    if not name.startswith("mcp__"):
        return None
    for mcp_name in sorted(mcp_names, key=len, reverse=True):
        prefix = f"mcp__{mcp_name}__"
        if name.startswith(prefix) and len(name) > len(prefix):
            return mcp_name, name[len(prefix) :]
    return None


def _as_mapping(tool: Any) -> Mapping[str, Any]:
    """Normalize an MCP tool object or dict into a mapping."""
    if isinstance(tool, Mapping):
        return tool
    dump = getattr(tool, "model_dump", None)
    if callable(dump):
        data = dump()
        if isinstance(data, Mapping):
            return data
    meta = getattr(tool, "meta", None) or getattr(tool, "_meta", None) or {}
    return {
        "name": getattr(tool, "name", ""),
        "meta": meta,
        "annotations": getattr(tool, "annotations", None),
    }


def _meta_of(tool: Any) -> Mapping[str, Any]:
    """Return the MCP ``_meta`` / ``meta`` object of a tool."""
    data = _as_mapping(tool)
    meta = data.get("meta") or data.get("_meta") or {}
    if hasattr(meta, "model_dump"):
        meta = meta.model_dump()
    return meta if isinstance(meta, Mapping) else {}


def tool_ui_binding(tool: Any) -> ToolUiBinding | None:
    """Extract MCP Apps metadata from a tool descriptor.

    Args:
        tool (`Any`):
            An MCP tool object or a mapping with ``meta``.

    Returns:
        `ToolUiBinding | None`:
            The UI binding, or ``None`` when the tool declares none.
    """
    meta = _meta_of(tool)
    ui = meta.get("ui") if isinstance(meta.get("ui"), Mapping) else {}
    resource_uri = None
    visibility: Iterable[str] | None = None
    if isinstance(ui, Mapping):
        raw_uri = ui.get("resourceUri")
        if isinstance(raw_uri, str) and raw_uri:
            resource_uri = raw_uri
        raw_visibility = ui.get("visibility")
        if isinstance(raw_visibility, (list, tuple)):
            visibility = [str(item) for item in raw_visibility]
    if resource_uri is None:
        legacy = meta.get("ui/resourceUri")
        if isinstance(legacy, str) and legacy:
            resource_uri = legacy
    if resource_uri is None and visibility is None:
        return None
    return ToolUiBinding(
        resource_uri=resource_uri,
        visibility=tuple(visibility) if visibility else _DEFAULT_VISIBILITY,
    )


def tool_visibility(tool: Any) -> tuple[str, ...]:
    """Return the MCP Apps visibility of a tool.

    Args:
        tool (`Any`):
            An MCP tool object or mapping.

    Returns:
        `tuple[str, ...]`:
            Visibility values. Defaults to ``("model", "app")``.
    """
    binding = tool_ui_binding(tool)
    if binding is None:
        return _DEFAULT_VISIBILITY
    return binding.visibility


def is_model_visible_tool(tool: Any) -> bool:
    """Return whether the agent is allowed to see this MCP tool."""
    return "model" in tool_visibility(tool)


def is_app_callable_tool(tool: Any) -> bool:
    """Return whether an MCP App is allowed to call this tool."""
    return "app" in tool_visibility(tool)


def is_app_only_tool(tool: Any) -> bool:
    """Return whether a tool is hidden from the model."""
    visibility = tool_visibility(tool)
    return "app" in visibility and "model" not in visibility


def tool_is_read_only(tool: Any) -> bool:
    """Return whether the MCP tool advertises ``readOnlyHint``."""
    data = _as_mapping(tool)
    annotations = data.get("annotations")
    if annotations is None:
        annotations = getattr(tool, "annotations", None)
    if annotations is None:
        return False
    if hasattr(annotations, "read_only_hint"):
        return bool(annotations.read_only_hint)
    if isinstance(annotations, Mapping):
        return bool(
            annotations.get("readOnlyHint")
            or annotations.get("read_only_hint"),
        )
    return False
