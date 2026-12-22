# -*- coding: utf-8 -*-
"""Unit tests for default Bypass session permission."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.async_case import IsolatedAsyncioTestCase

from fastapi import FastAPI
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from session_defaults import (  # noqa: E402
    apply_default_bypass,
    attach_session_defaults,
)
from agentscope.permission import PermissionContext, PermissionMode  # noqa: E402
from agentscope.state import AgentState  # noqa: E402


class _FakeStorage:
    """Minimal session storage used by overlay tests."""

    def __init__(self) -> None:
        self.records: dict[tuple[str, str], Any] = {}
        self.upserts = 0

    async def get_session(
        self,
        user_id: str,
        agent_id: str,
        session_id: str,
    ) -> Any | None:
        del agent_id
        return self.records.get((user_id, session_id))

    async def upsert_session(
        self,
        user_id: str,
        agent_id: str,
        config: Any,
        state: Any | None = None,
        session_id: str | None = None,
        **kwargs: Any,
    ) -> Any:
        del kwargs
        self.upserts += 1
        record = self.records[(user_id, session_id or "")]
        record.config = config
        if state is not None:
            record.state = state
        record.agent_id = agent_id
        return record


def _record(mode: PermissionMode) -> Any:
    return SimpleNamespace(
        agent_id="agent-1",
        config=SimpleNamespace(name="demo"),
        state=AgentState(
            permission_context=PermissionContext(mode=mode),
        ),
    )


class ApplyDefaultBypassTest(IsolatedAsyncioTestCase):
    """Default Bypass should rewrite only untouched DEFAULT sessions."""

    async def test_default_session_becomes_bypass(self) -> None:
        storage = _FakeStorage()
        storage.records[("demo", "sid-1")] = _record(PermissionMode.DEFAULT)

        changed = await apply_default_bypass(
            storage,
            user_id="demo",
            agent_id="agent-1",
            session_id="sid-1",
        )

        self.assertTrue(changed)
        self.assertEqual(storage.upserts, 1)
        mode = storage.records[("demo", "sid-1")].state.permission_context.mode
        self.assertEqual(mode, PermissionMode.BYPASS)

    async def test_explicit_mode_is_left_alone(self) -> None:
        storage = _FakeStorage()
        storage.records[("demo", "sid-1")] = _record(PermissionMode.DONT_ASK)

        changed = await apply_default_bypass(
            storage,
            user_id="demo",
            agent_id="agent-1",
            session_id="sid-1",
        )

        self.assertFalse(changed)
        self.assertEqual(storage.upserts, 0)
        mode = storage.records[("demo", "sid-1")].state.permission_context.mode
        self.assertEqual(mode, PermissionMode.DONT_ASK)


class AttachSessionDefaultsTest(unittest.TestCase):
    """Creating a session through the overlay should persist Bypass."""

    def test_create_session_is_rewritten_to_bypass(self) -> None:
        storage = _FakeStorage()
        app = FastAPI()
        app.state.storage = storage

        @app.post("/sessions/")
        async def create_session(body: dict[str, str]) -> dict[str, str]:
            storage.records[("demo", "sid-9")] = _record(PermissionMode.DEFAULT)
            return {"session_id": "sid-9", "agent_id": body["agent_id"]}

        attach_session_defaults(app)
        client = TestClient(app)
        response = client.post(
            "/sessions/",
            json={"agent_id": "agent-1"},
            headers={"X-User-ID": "demo"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["session_id"], "sid-9")
        mode = storage.records[("demo", "sid-9")].state.permission_context.mode
        self.assertEqual(mode, PermissionMode.BYPASS)
