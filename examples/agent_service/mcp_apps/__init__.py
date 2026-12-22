# -*- coding: utf-8 -*-
"""MCP Apps host overlay for the AgentScope example service.

This package extends the example agent service without modifying the
AgentScope SDK. Attach it after :func:`~agentscope.app.create_app`.
"""
from .attach import attach_mcp_apps, build_mcp_apps_middleware_factory

__all__ = [
    "attach_mcp_apps",
    "build_mcp_apps_middleware_factory",
]
