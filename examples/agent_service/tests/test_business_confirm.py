# -*- coding: utf-8 -*-
"""Unit tests for business confirmation overlay."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.async_case import IsolatedAsyncioTestCase

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from business_confirm import (  # noqa: E402
    BUSINESS_CONFIRM_PROMPT,
    BusinessConfirmMiddleware,
    build_business_confirm_middleware_factory,
)
from mcp_apps.middleware import McpAppsMiddleware  # noqa: E402


class BusinessConfirmPromptTest(IsolatedAsyncioTestCase):
    """The overlay should ask for business confirmation, not tool permission."""

    async def test_prompt_requires_ask_user_before_writes(self) -> None:
        middleware = BusinessConfirmMiddleware()
        prompt = await middleware.on_system_prompt(
            SimpleNamespace(),
            "You are a helpful assistant.",
        )

        self.assertIn("You are a helpful assistant.", prompt)
        self.assertIn(BUSINESS_CONFIRM_PROMPT, prompt)
        self.assertIn("AskUser", prompt)
        self.assertIn("requires_confirmation", prompt)
        self.assertNotIn("permission dialog", prompt.lower())

    async def test_prompt_is_not_duplicated(self) -> None:
        middleware = BusinessConfirmMiddleware()
        once = await middleware.on_system_prompt(SimpleNamespace(), "Base")
        twice = await middleware.on_system_prompt(SimpleNamespace(), once)
        self.assertEqual(once, twice)


class BusinessConfirmFactoryTest(IsolatedAsyncioTestCase):
    """The factory should keep MCP Apps middleware and add confirmation."""

    async def test_factory_appends_confirm_middleware(self) -> None:
        factory = build_business_confirm_middleware_factory()
        middlewares = await factory("demo", "agent-1", "sid-1", object())
        self.assertEqual(len(middlewares), 1)
        self.assertIsInstance(middlewares[0], BusinessConfirmMiddleware)

    async def test_factory_keeps_inner_mcp_apps_middleware(self) -> None:
        async def inner(
            user_id: str,
            agent_id: str,
            session_id: str,
            workspace: object,
        ) -> list[McpAppsMiddleware]:
            del user_id
            return [McpAppsMiddleware(workspace, agent_id, session_id)]

        factory = build_business_confirm_middleware_factory(inner)
        middlewares = await factory("demo", "agent-1", "sid-1", object())
        self.assertEqual(len(middlewares), 2)
        self.assertIsInstance(middlewares[0], McpAppsMiddleware)
        self.assertIsInstance(middlewares[1], BusinessConfirmMiddleware)
