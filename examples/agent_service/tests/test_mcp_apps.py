# -*- coding: utf-8 -*-
"""Unit tests for the MCP Apps overlay."""
from __future__ import annotations

import sys
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Any, AsyncGenerator
from unittest.async_case import IsolatedAsyncioTestCase

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from mcp_apps.catalog import (  # noqa: E402
    MCP_APP_METADATA_KEY,
    agentscope_tool_name,
    is_app_only_tool,
    is_model_visible_tool,
    parse_agentscope_mcp_tool_name,
    tool_ui_binding,
)
from mcp_apps.csp import build_csp_header  # noqa: E402
from mcp_apps.mcp_io import serialize_tool_result  # noqa: E402
from mcp_apps.middleware import McpAppsMiddleware  # noqa: E402
from mcp_apps.tokens import (  # noqa: E402
    McpAppViewClaims,
    sign_view_token,
    verify_view_token,
)
from agentscope.message import ToolCallBlock, ToolCallState  # noqa: E402
from agentscope.tool import ToolResponse  # noqa: E402


INVOICE_TOOL = {
    "name": "data_show_contract_oa_invoice_create",
    "meta": {
        "ui": {
            "visibility": ["model", "app"],
            "resourceUri": "ui://data/pm/contract-oa-invoice-create/v25",
        },
    },
}
APP_ONLY_TOOL = {
    "name": "data_submit_oa_invoice",
    "meta": {"ui": {"visibility": ["app"]}},
}
PLAIN_TOOL = {"name": "platform_whoami", "meta": {}}


class CatalogTest(unittest.TestCase):
    """Tool metadata parsing and visibility rules."""

    def test_agentscope_tool_name(self) -> None:
        self.assertEqual(
            agentscope_tool_name(
                "bgi-mcp-gateway-test-tianyi",
                "data_show_contract_oa_invoice_create",
            ),
            "mcp__bgi-mcp-gateway-test-tianyi__data_show_contract_oa_invoice_create",
        )

    def test_parse_tool_name_prefers_longest_mcp_name(self) -> None:
        parsed = parse_agentscope_mcp_tool_name(
            "mcp__bgi-mcp-gateway-test-tianyi__data_show_contract_oa_invoice_create",
            ["playwright", "bgi-mcp-gateway-test-tianyi"],
        )
        self.assertEqual(
            parsed,
            (
                "bgi-mcp-gateway-test-tianyi",
                "data_show_contract_oa_invoice_create",
            ),
        )

    def test_ui_binding_reads_nested_resource_uri(self) -> None:
        binding = tool_ui_binding(INVOICE_TOOL)
        self.assertIsNotNone(binding)
        assert binding is not None
        self.assertEqual(
            binding.resource_uri,
            "ui://data/pm/contract-oa-invoice-create/v25",
        )
        self.assertEqual(binding.visibility, ("model", "app"))

    def test_ui_binding_reads_deprecated_flat_key(self) -> None:
        binding = tool_ui_binding(
            {
                "name": "legacy",
                "meta": {"ui/resourceUri": "ui://legacy/app"},
            },
        )
        self.assertIsNotNone(binding)
        assert binding is not None
        self.assertEqual(binding.resource_uri, "ui://legacy/app")

    def test_app_only_tools_are_hidden_from_the_model(self) -> None:
        self.assertTrue(is_app_only_tool(APP_ONLY_TOOL))
        self.assertFalse(is_model_visible_tool(APP_ONLY_TOOL))
        self.assertTrue(is_model_visible_tool(INVOICE_TOOL))
        self.assertTrue(is_model_visible_tool(PLAIN_TOOL))

    def test_plain_tools_have_no_ui_binding(self) -> None:
        self.assertIsNone(tool_ui_binding(PLAIN_TOOL))


class TokenAndCspTest(unittest.TestCase):
    """View tokens and CSP headers."""

    def test_view_token_round_trip(self) -> None:
        claims = McpAppViewClaims(
            user_id="demo",
            agent_id="agent-1",
            session_id="session-1",
            mcp_name="bgi-mcp-gateway-test-tianyi",
            resource_uri="ui://data/pm/contract-oa-invoice-create/v25",
        )
        token, expires_at = sign_view_token("secret", claims, ttl=30)
        self.assertGreater(expires_at, int(time.time()))
        restored = verify_view_token("secret", token)
        self.assertEqual(restored, claims)

    def test_view_token_rejects_tampering(self) -> None:
        claims = McpAppViewClaims(
            user_id="demo",
            agent_id="agent-1",
            session_id="session-1",
            mcp_name="mcp",
            resource_uri="ui://app",
        )
        token, _ = sign_view_token("secret", claims, ttl=30)
        with self.assertRaises(ValueError):
            verify_view_token("secret", token + "x")

    def test_csp_allows_declared_resource_domains(self) -> None:
        header = build_csp_header(
            {"resourceDomains": ["https://esm.sh"]},
            frame_ancestors=["http://localhost:5173"],
        )
        self.assertIn("https://esm.sh", header)
        self.assertIn("frame-ancestors http://localhost:5173", header)
        self.assertIn("object-src 'none'", header)
        self.assertIn("script-src", header)

    def test_csp_allows_unsafe_eval_for_in_document_templates(self) -> None:
        header = build_csp_header(
            {"resourceDomains": ["https://esm.sh"]},
            frame_ancestors=["http://localhost:5173"],
        )
        script_src = next(
            part.strip()
            for part in header.split(";")
            if part.strip().startswith("script-src")
        )
        self.assertIn("'unsafe-eval'", script_src)

    def test_serialize_tool_result_drops_null_protocol_fields(self) -> None:
        payload = serialize_tool_result(
            {
                "_meta": None,
                "content": [
                    {
                        "type": "text",
                        "text": '{"ok":true,"rows":[]}',
                        "annotations": None,
                        "_meta": None,
                    },
                ],
                "structuredContent": {"ok": True, "rows": [], "total": 0},
                "isError": False,
                "resultType": "complete",
            },
        )
        self.assertNotIn("_meta", payload)
        self.assertEqual(payload["content"][0]["type"], "text")
        self.assertEqual(payload["content"][0]["text"], '{"ok":true,"rows":[]}')
        self.assertNotIn("annotations", payload["content"][0])
        self.assertNotIn("_meta", payload["content"][0])
        self.assertEqual(payload["structuredContent"]["ok"], True)
        self.assertIs(payload["isError"], False)

    def test_serialize_tool_result_drops_nulls_from_model_dump(self) -> None:
        class _FakeResult:
            def model_dump(self, mode: str = "json", by_alias: bool = True) -> dict[str, Any]:
                del mode, by_alias
                return {
                    "_meta": None,
                    "content": [
                        {
                            "type": "text",
                            "text": '{"ok":true,"rows":[]}',
                            "annotations": None,
                            "_meta": None,
                        },
                    ],
                    "structuredContent": {
                        "ok": True,
                        "rows": [{"id": "1", "name": None}],
                        "total": 0,
                    },
                    "isError": False,
                }

        payload = serialize_tool_result(_FakeResult())
        self.assertNotIn("_meta", payload)
        self.assertNotIn("annotations", payload["content"][0])
        self.assertNotIn("_meta", payload["content"][0])
        self.assertIsNone(payload["structuredContent"]["rows"][0]["name"])
        self.assertIs(payload["isError"], False)


class _FakeWorkspace:
    """Minimal workspace stand-in for middleware tests."""

    def __init__(self, tools_by_mcp: dict[str, list[dict[str, Any]]]) -> None:
        self._tools_by_mcp = tools_by_mcp

    async def list_mcps(
        self,
        *,
        agent_id: str | None = None,
        session_id: str | None = None,
    ) -> list[Any]:
        del agent_id, session_id
        clients = []
        for name, tools in self._tools_by_mcp.items():
            clients.append(
                SimpleNamespace(
                    name=name,
                    list_raw_tools=self._list_factory(tools),
                    _discover_tools=self._list_factory(tools),
                ),
            )
        return clients

    @staticmethod
    def _list_factory(tools: list[dict[str, Any]]):
        async def _list() -> list[Any]:
            return [
                SimpleNamespace(
                    name=item["name"],
                    meta=item.get("meta") or {},
                    model_dump=lambda item=item: item,
                )
                for item in tools
            ]

        return _list


class MiddlewareTest(IsolatedAsyncioTestCase):
    """Agent middleware hides app-only tools and tags UI results."""

    async def test_on_model_call_hides_app_only_tools(self) -> None:
        middleware = McpAppsMiddleware(
            workspace=_FakeWorkspace(
                {
                    "bgi": [INVOICE_TOOL, APP_ONLY_TOOL, PLAIN_TOOL],
                },
            ),
            agent_id="agent-1",
            session_id="session-1",
        )
        captured: dict[str, Any] = {}

        async def next_handler(**kwargs: Any) -> str:
            captured.update(kwargs)
            return "ok"

        result = await middleware.on_model_call(
            agent=SimpleNamespace(),
            input_kwargs={
                "tools": [
                    {
                        "type": "function",
                        "function": {
                            "name": "mcp__bgi__data_show_contract_oa_invoice_create",
                        },
                    },
                    {
                        "type": "function",
                        "function": {"name": "mcp__bgi__data_submit_oa_invoice"},
                    },
                    {
                        "type": "function",
                        "function": {"name": "mcp__bgi__platform_whoami"},
                    },
                    {
                        "type": "function",
                        "function": {"name": "Read"},
                    },
                ],
            },
            next_handler=next_handler,
        )
        self.assertEqual(result, "ok")
        names = [item["function"]["name"] for item in captured["tools"]]
        self.assertEqual(
            names,
            [
                "mcp__bgi__data_show_contract_oa_invoice_create",
                "mcp__bgi__platform_whoami",
                "Read",
            ],
        )

    async def test_on_acting_attaches_ui_metadata(self) -> None:
        middleware = McpAppsMiddleware(
            workspace=_FakeWorkspace({"bgi": [INVOICE_TOOL]}),
            agent_id="agent-1",
            session_id="session-1",
        )
        tool_call = ToolCallBlock(
            id="call-1",
            name="mcp__bgi__data_show_contract_oa_invoice_create",
            input="{}",
            state=ToolCallState.PENDING,
        )

        async def next_handler(**kwargs: Any) -> AsyncGenerator:
            del kwargs
            yield ToolResponse(content=[], metadata={"keep": True})

        items = [
            item
            async for item in middleware.on_acting(
                agent=SimpleNamespace(),
                input_kwargs={"tool_call": tool_call},
                next_handler=next_handler,
            )
        ]
        self.assertEqual(len(items), 1)
        metadata = items[0].metadata
        self.assertTrue(metadata["keep"])
        ui = metadata[MCP_APP_METADATA_KEY]
        self.assertEqual(ui["mcp_name"], "bgi")
        self.assertEqual(
            ui["resource_uri"],
            "ui://data/pm/contract-oa-invoice-create/v25",
        )
        self.assertEqual(
            ui["tool_name"],
            "data_show_contract_oa_invoice_create",
        )


if __name__ == "__main__":
    unittest.main()
