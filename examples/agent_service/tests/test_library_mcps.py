# -*- coding: utf-8 -*-
"""Unit tests for attaching library MCPs to every session."""
from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.async_case import IsolatedAsyncioTestCase

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from library_mcps import (  # noqa: E402
    build_library_mcp_middleware_factory,
    ensure_library_mcps,
)


class _FakeStorage:
    """Library storage used by overlay tests."""

    def __init__(self, records: list[Any]) -> None:
        self._records = records

    async def list_mcps(self, user_id: str) -> list[Any]:
        del user_id
        return list(self._records)


class _FakeWorkspace:
    """Workspace that records MCP attachments for one session."""

    def __init__(self, names: list[str] | None = None) -> None:
        self.names = list(names or [])
        self.added: list[str] = []

    async def list_mcps(
        self,
        *,
        agent_id: str | None = None,
        session_id: str | None = None,
    ) -> list[Any]:
        del agent_id, session_id
        return [SimpleNamespace(name=name) for name in self.names]

    async def add_mcp(
        self,
        mcp_client: Any,
        *,
        agent_id: str | None = None,
        session_id: str | None = None,
    ) -> Any:
        del agent_id, session_id
        self.names.append(mcp_client.name)
        self.added.append(mcp_client.name)
        return mcp_client


def _record(name: str, enabled: bool = True) -> Any:
    return SimpleNamespace(
        enabled=enabled,
        client=SimpleNamespace(
            name=name,
            model_dump=lambda mode="json": {"name": name},
        ),
    )


class EnsureLibraryMcpsTest(IsolatedAsyncioTestCase):
    """Enabled library connectors should be present on the session."""

    async def test_missing_library_mcp_is_attached(self) -> None:
        storage = _FakeStorage([_record("bgi-mcp-gateway-test-tianyi")])
        workspace = _FakeWorkspace(["playwright"])

        added = await ensure_library_mcps(
            storage,
            workspace,
            user_id="demo",
            agent_id="agent-1",
            session_id="sid-1",
        )

        self.assertEqual(added, ["bgi-mcp-gateway-test-tianyi"])
        self.assertEqual(
            workspace.names,
            ["playwright", "bgi-mcp-gateway-test-tianyi"],
        )

    async def test_already_attached_mcp_is_skipped(self) -> None:
        storage = _FakeStorage([_record("bgi-mcp-gateway-test-tianyi")])
        workspace = _FakeWorkspace(
            ["playwright", "bgi-mcp-gateway-test-tianyi"],
        )

        added = await ensure_library_mcps(
            storage,
            workspace,
            user_id="demo",
            agent_id="agent-1",
            session_id="sid-1",
        )

        self.assertEqual(added, [])
        self.assertEqual(workspace.added, [])

    async def test_disabled_library_mcp_is_not_attached(self) -> None:
        storage = _FakeStorage(
            [_record("bgi-mcp-gateway-test-tianyi", enabled=False)],
        )
        workspace = _FakeWorkspace(["playwright"])

        added = await ensure_library_mcps(
            storage,
            workspace,
            user_id="demo",
            agent_id="agent-1",
            session_id="sid-1",
        )

        self.assertEqual(added, [])
        self.assertEqual(workspace.names, ["playwright"])


class LibraryMcpFactoryTest(IsolatedAsyncioTestCase):
    """Agent assembly should attach library MCPs before the turn."""

    async def test_factory_attaches_library_mcps(self) -> None:
        storage = _FakeStorage([_record("bgi-mcp-gateway-test-tianyi")])
        workspace = _FakeWorkspace(["playwright"])
        factory = build_library_mcp_middleware_factory(storage)
        middlewares = await factory("demo", "agent-1", "sid-1", workspace)

        self.assertEqual(middlewares, [])
        self.assertEqual(workspace.added, ["bgi-mcp-gateway-test-tianyi"])
