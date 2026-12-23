# -*- coding: utf-8 -*-
"""Unit tests for plaza store, auth and subscription policy."""
from __future__ import annotations

import sys
from pathlib import Path
from unittest.async_case import IsolatedAsyncioTestCase

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bot_plaza.agent_ext import build_bot_tool_factory  # noqa: E402
from bot_plaza.auth import hash_password, verify_password  # noqa: E402
from bot_plaza.policy import BotSubscriptionPolicy  # noqa: E402
from bot_plaza.router import attach_group_members, can_delete_bot  # noqa: E402
from bot_plaza.store import PlazaStore  # noqa: E402
from agentscope.app.access import ResourceKind  # noqa: E402


class PlazaStoreTest(IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.db = Path(__file__).resolve().parent / "tmp-plaza.sqlite"
        if self.db.exists():
            self.db.unlink()
        self.store = PlazaStore(self.db)
        self.store.seed_if_empty()

    def tearDown(self) -> None:
        if self.db.exists():
            self.db.unlink()

    def test_home_groups_include_member_bot_avatars(self) -> None:
        self.store.execute(
            """
            INSERT INTO groups(id, tenant_id, owner_id, name, default_bot_id, created_at)
            VALUES (?, 'tenant-default', 'demo', '产品推进群', 'bot-sec', ?)
            """,
            ("group-product", "2026-12-23T00:00:00+00:00"),
        )
        self.store.execute(
            """
            INSERT INTO group_members(group_id, member_type, member_id, display_name)
            VALUES (?, 'user', 'demo', '集团董事长')
            """,
            ("group-product",),
        )
        for bot_id, name in (("bot-sec", "集团秘书长"), ("bot-doc", "文档"), ("bot-research", "调研")):
            self.store.execute(
                """
                INSERT INTO group_members(group_id, member_type, member_id, display_name)
                VALUES (?, 'bot', ?, ?)
                """,
                ("group-product", bot_id, name),
            )
        groups = [{"id": "group-product", "name": "产品推进群"}]
        attach_group_members(
            self.store,
            groups,
            [
                {"agent_id": "bot-sec", "name": "集团秘书长", "avatar_url": "sec.png"},
                {"agent_id": "bot-doc", "name": "文档", "avatar_url": ""},
                {"agent_id": "bot-research", "name": "调研", "avatar_url": "research.png"},
            ],
        )
        self.assertEqual(
            groups[0]["members"],
            [
                {
                    "member_type": "bot",
                    "member_id": "bot-sec",
                    "display_name": "集团秘书长",
                    "avatar_url": "sec.png",
                },
                {
                    "member_type": "bot",
                    "member_id": "bot-doc",
                    "display_name": "文档",
                    "avatar_url": "",
                },
                {
                    "member_type": "bot",
                    "member_id": "bot-research",
                    "display_name": "调研",
                    "avatar_url": "research.png",
                },
            ],
        )

    def test_primary_bot_cannot_be_deleted(self) -> None:
        user = {"primary_bot_id": "bot-primary"}
        self.assertFalse(can_delete_bot(user, "bot-primary"))
        self.assertTrue(can_delete_bot(user, "bot-other"))
        self.assertTrue(can_delete_bot({"primary_bot_id": ""}, "bot-other"))

    def test_password_roundtrip(self) -> None:
        hashed = hash_password("demo123")
        self.assertTrue(verify_password("demo123", hashed))
        self.assertFalse(verify_password("bad", hashed))

    def test_login_and_token(self) -> None:
        user = self.store.authenticate("demo", "demo123")
        self.assertIsNotNone(user)
        loaded = self.store.user_by_token(user["token"])
        self.assertEqual(loaded["id"], "demo")

    def test_purge_bot_removes_listing_so_restore_cannot_revive_it(self) -> None:
        agent_id = "bot-meeting"
        self.store.upsert_profile(agent_id, "demo", summary="准备议程、纪要和待办。")
        self.store.execute(
            """
            INSERT INTO listings(
                id, tenant_id, publisher_id, agent_id, owner_id, name, avatar_url,
                summary, category, status, subscribe_count, rating_avg, rating_count,
                created_at, updated_at
            ) VALUES (?, 'tenant-default', 'demo', ?, 'demo', '会议', '', '准备议程', '通用',
                      'published', 1, 0, 0, ?, ?)
            """,
            ("listing-meeting", agent_id, "2026-12-23T00:00:00+00:00", "2026-12-23T00:00:00+00:00"),
        )
        self.store.execute(
            "INSERT INTO subscriptions(user_id, listing_id, created_at) VALUES (?, ?, ?)",
            ("alice", "listing-meeting", "2026-12-23T00:00:00+00:00"),
        )
        self.store.purge_bot("demo", agent_id)
        self.assertIsNone(self.store.query_one("SELECT agent_id FROM profiles WHERE agent_id = ?", (agent_id,)))
        self.assertIsNone(self.store.query_one("SELECT id FROM listings WHERE agent_id = ?", (agent_id,)))
        self.assertEqual(
            self.store.query("SELECT listing_id FROM subscriptions WHERE listing_id = ?", ("listing-meeting",)),
            [],
        )

    def test_delete_thread_removes_messages_and_inbox(self) -> None:
        thread_id = "thread-cleanup"
        self.store.execute(
            "INSERT INTO threads(id, user_id, bot_a, bot_b, created_at) VALUES (?, ?, ?, ?, ?)",
            (thread_id, "demo", "bot-a", "bot-b", "2026-12-23T00:00:00+00:00"),
        )
        self.store.execute(
            """
            INSERT INTO thread_messages(id, thread_id, sender_bot_id, content, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            ("msg-1", thread_id, "bot-a", "互聊测试消息", "2026-12-23T00:00:00+00:00"),
        )
        self.store.execute(
            """
            INSERT INTO inbox(id, user_id, kind, ref_id, title, preview, unread, updated_at)
            VALUES (?, ?, 'thread', ?, 'Bot 互聊', '互聊测试消息', 1, ?)
            """,
            ("inbox-1", "demo", thread_id, "2026-12-23T00:00:00+00:00"),
        )
        deleted = self.store.delete_thread("demo", thread_id)
        self.assertTrue(deleted)
        self.assertIsNone(self.store.query_one("SELECT id FROM threads WHERE id = ?", (thread_id,)))
        self.assertEqual(self.store.query("SELECT id FROM thread_messages WHERE thread_id = ?", (thread_id,)), [])
        self.assertIsNone(
            self.store.query_one(
                "SELECT ref_id FROM inbox WHERE user_id = ? AND kind = 'thread' AND ref_id = ?",
                ("demo", thread_id),
            )
        )
        self.assertFalse(self.store.delete_thread("alice", thread_id))

    def test_folder_move_and_sidebar(self) -> None:
        first = "folder-a"
        second = "folder-b"
        now = "2026-01-01T00:00:00+00:00"
        self.store.execute(
            "INSERT INTO folders(id, user_id, name, sort_order, created_at) VALUES (?, ?, ?, ?, ?)",
            (first, "demo", "华大公司", 0, now),
        )
        self.store.execute(
            "INSERT INTO folders(id, user_id, name, sort_order, created_at) VALUES (?, ?, ?, ?, ?)",
            (second, "demo", "先机科技", 1, now),
        )
        self.store.move_folder_item("demo", "bot", "bot-1", first)
        items = self.store.query("SELECT folder_id FROM folder_items WHERE item_id = ?", ("bot-1",))
        self.assertEqual([row["folder_id"] for row in items], [first])
        self.store.move_folder_item("demo", "bot", "bot-1", second)
        items = self.store.query("SELECT folder_id FROM folder_items WHERE item_id = ?", ("bot-1",))
        self.assertEqual([row["folder_id"] for row in items], [second])
        self.store.move_folder_item("demo", "bot", "bot-1", None)
        items = self.store.query("SELECT folder_id FROM folder_items WHERE item_id = ?", ("bot-1",))
        self.assertEqual(items, [])
        self.store.reorder_folder("demo", second, "up")
        folders = self.store.query(
            "SELECT id FROM folders WHERE user_id = ? ORDER BY sort_order, created_at",
            ("demo",),
        )
        self.assertEqual([row["id"] for row in folders], [second, first])
        pinned = self.store.upsert_sidebar("demo", "bot", "bot-1", pinned=1)
        self.assertEqual(pinned["pinned"], 1)
        hidden = self.store.upsert_sidebar("demo", "bot", "bot-1", hidden=1)
        self.assertEqual(hidden["hidden"], 1)
        self.assertEqual(self.store.unique_folder_name("demo", "华大公司"), "华大公司 2")

    async def test_subscription_policy(self) -> None:
        now = "2026-01-01T00:00:00+00:00"
        self.store.execute(
            """
            INSERT INTO listings(
                id, tenant_id, publisher_id, agent_id, owner_id, name, status,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, 'published', ?, ?)
            """,
            ("lst1", "tenant-default", "demo", "agent-1", "demo", "院长", now, now),
        )
        self.store.execute(
            "INSERT INTO subscriptions(user_id, listing_id, created_at) VALUES (?, ?, ?)",
            ("alice", "lst1", now),
        )
        policy = BotSubscriptionPolicy(self.store)
        refs = await policy.list_accessible("alice", ResourceKind.AGENT, None)  # type: ignore[arg-type]
        self.assertEqual(len(refs), 1)
        self.assertEqual(refs[0].resource_id, "agent-1")
        hidden = await policy.list_accessible("admin", ResourceKind.AGENT, None)  # type: ignore[arg-type]
        self.assertEqual(hidden, [])

    async def test_plaza_tools_can_list_templates(self) -> None:
        tools = await build_bot_tool_factory(self.store)("demo", "agent-1", "session-1")
        names = {tool.name for tool in tools}
        self.assertEqual(
            names,
            {
                "plaza_list_templates",
                "plaza_create_bot",
                "plaza_create_group",
                "plaza_handoff",
                "plaza_start_thread",
            },
        )
        listing = tools[0]
        result = await listing()
        text = "".join(getattr(block, "text", "") for block in getattr(result, "content", []) or [])
        if not text:
            text = str(result)
        self.assertIn("tpl-research", text)
