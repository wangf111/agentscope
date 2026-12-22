# -*- coding: utf-8 -*-
"""HTTP routes that let the example Web UI host MCP Apps."""
from __future__ import annotations

import os
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from agentscope.app.deps import (
    get_current_user_id,
    get_download_secret,
    get_workspace_service,
)
from agentscope.app._service import WorkspaceService

from .csp import build_csp_header
from .mcp_io import (
    call_app_tool,
    find_mcp_client,
    list_app_tools,
    read_ui_resource,
    resolve_tool,
)
from .tokens import McpAppViewClaims, sign_view_token, verify_view_token

mcp_apps_router = APIRouter(prefix="/mcp-apps", tags=["mcp-apps"])

_DEFAULT_FRAME_ANCESTORS = (
    "http://localhost:5173",
    "http://127.0.0.1:5173",
)


class ResolveRequest(BaseModel):
    """Lookup payload for a completed MCP tool call."""

    agent_id: str
    session_id: str
    tool_name: str


class ViewTokenRequest(BaseModel):
    """Request a short-lived iframe token."""

    agent_id: str
    session_id: str
    mcp_name: str
    resource_uri: str


class AppToolCallRequest(BaseModel):
    """Proxy an MCP App ``tools/call``."""

    agent_id: str
    session_id: str
    mcp_name: str
    name: str
    arguments: dict[str, Any] = Field(default_factory=dict)


class AppToolListRequest(BaseModel):
    """List App-callable tools for one MCP."""

    agent_id: str
    session_id: str
    mcp_name: str


def _frame_ancestors() -> list[str]:
    """Return origins allowed to embed MCP App iframes."""
    raw = os.getenv("MCP_APPS_FRAME_ANCESTORS", "")
    if raw.strip():
        return [item.strip() for item in raw.split(",") if item.strip()]
    return list(_DEFAULT_FRAME_ANCESTORS)


def _ui_meta(resource_meta: dict[str, Any]) -> dict[str, Any]:
    """Return the ``ui`` metadata object from a resource."""
    ui = resource_meta.get("ui") if isinstance(resource_meta, dict) else None
    return ui if isinstance(ui, dict) else {}


@mcp_apps_router.post("/resolve")
async def resolve_mcp_app(
    body: ResolveRequest,
    user_id: str = Depends(get_current_user_id),
    workspace_service: WorkspaceService = Depends(get_workspace_service),
) -> dict[str, Any]:
    """Resolve whether a tool call should render as an MCP App."""
    workspace = await workspace_service.resolve(
        user_id,
        body.agent_id,
        body.session_id,
    )
    binding = await resolve_tool(
        workspace,
        body.agent_id,
        body.session_id,
        body.tool_name,
    )
    if binding is None:
        return {"app": None}
    return {"app": binding}


@mcp_apps_router.post("/view-token")
async def create_view_token(
    body: ViewTokenRequest,
    user_id: str = Depends(get_current_user_id),
    workspace_service: WorkspaceService = Depends(get_workspace_service),
    secret: str = Depends(get_download_secret),
) -> dict[str, Any]:
    """Mint a token the iframe can use to load host-served HTML."""
    workspace = await workspace_service.resolve(
        user_id,
        body.agent_id,
        body.session_id,
    )
    try:
        await find_mcp_client(
            workspace,
            body.agent_id,
            body.session_id,
            body.mcp_name,
        )
    except KeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"MCP {body.mcp_name!r} is not attached to this session.",
        ) from exc
    if not body.resource_uri.startswith("ui://"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="MCP App resources must use the ui:// scheme.",
        )
    token, expires_at = sign_view_token(
        secret,
        McpAppViewClaims(
            user_id=user_id,
            agent_id=body.agent_id,
            session_id=body.session_id,
            mcp_name=body.mcp_name,
            resource_uri=body.resource_uri,
        ),
    )
    return {"token": token, "expires_at": expires_at}


@mcp_apps_router.get("/view")
async def render_mcp_app_view(
    request: Request,
    token: str = Query(...),
    workspace_service: WorkspaceService = Depends(get_workspace_service),
    secret: str = Depends(get_download_secret),
) -> HTMLResponse:
    """Serve MCP App HTML from the host with CSP headers."""
    del request
    try:
        claims = verify_view_token(secret, token)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(exc),
        ) from exc
    workspace = await workspace_service.resolve(
        claims.user_id,
        claims.agent_id,
        claims.session_id,
    )
    try:
        client = await find_mcp_client(
            workspace,
            claims.agent_id,
            claims.session_id,
            claims.mcp_name,
        )
        resource = await read_ui_resource(client, claims.resource_uri)
    except KeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"MCP {claims.mcp_name!r} is not attached to this session.",
        ) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Failed to read MCP App resource: {exc}",
        ) from exc
    ui_meta = _ui_meta(resource.get("meta") or {})
    headers = {
        "Content-Security-Policy": build_csp_header(
            ui_meta.get("csp") if isinstance(ui_meta.get("csp"), dict) else None,
            frame_ancestors=_frame_ancestors(),
        ),
        "Cache-Control": "no-store",
        "X-Content-Type-Options": "nosniff",
    }
    return HTMLResponse(
        content=resource["html"],
        media_type="text/html; charset=utf-8",
        headers=headers,
    )


@mcp_apps_router.post("/tools/call")
async def proxy_app_tool_call(
    body: AppToolCallRequest,
    user_id: str = Depends(get_current_user_id),
    workspace_service: WorkspaceService = Depends(get_workspace_service),
) -> dict[str, Any]:
    """Proxy an App tool call to the originating MCP server."""
    workspace = await workspace_service.resolve(
        user_id,
        body.agent_id,
        body.session_id,
    )
    try:
        client = await find_mcp_client(
            workspace,
            body.agent_id,
            body.session_id,
            body.mcp_name,
        )
        return await call_app_tool(client, body.name, body.arguments)
    except KeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Unknown MCP tool {body.name!r}.",
        ) from exc
    except PermissionError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Tool {body.name!r} is not callable by MCP Apps.",
        ) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"MCP App tool call failed: {exc}",
        ) from exc


@mcp_apps_router.post("/tools/list")
async def proxy_app_tool_list(
    body: AppToolListRequest,
    user_id: str = Depends(get_current_user_id),
    workspace_service: WorkspaceService = Depends(get_workspace_service),
) -> dict[str, Any]:
    """List App-callable tools for the originating MCP server."""
    workspace = await workspace_service.resolve(
        user_id,
        body.agent_id,
        body.session_id,
    )
    try:
        client = await find_mcp_client(
            workspace,
            body.agent_id,
            body.session_id,
            body.mcp_name,
        )
        return {"tools": await list_app_tools(client)}
    except KeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"MCP {body.mcp_name!r} is not attached to this session.",
        ) from exc
