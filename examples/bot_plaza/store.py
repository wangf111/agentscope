# -*- coding: utf-8 -*-
"""SQLite persistence for the bot plaza overlay."""
from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .auth import hash_password, new_token, verify_password

_LOCK = threading.Lock()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _id() -> str:
    return uuid.uuid4().hex


class PlazaStore:
    """Overlay database kept outside AgentScope core storage."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._init()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    def _init(self) -> None:
        with _LOCK:
            conn = self._connect()
            try:
                conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS tenants (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS users (
                    id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL,
                    username TEXT NOT NULL UNIQUE,
                    display_name TEXT NOT NULL,
                    password_hash TEXT NOT NULL,
                    roles TEXT NOT NULL,
                    avatar_url TEXT DEFAULT '',
                    primary_bot_id TEXT DEFAULT '',
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS tokens (
                    token TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS listings (
                    id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL,
                    publisher_id TEXT NOT NULL,
                    agent_id TEXT NOT NULL,
                    owner_id TEXT NOT NULL,
                    name TEXT NOT NULL,
                    avatar_url TEXT DEFAULT '',
                    summary TEXT DEFAULT '',
                    category TEXT DEFAULT '通用',
                    status TEXT NOT NULL,
                    subscribe_count INTEGER DEFAULT 0,
                    rating_avg REAL DEFAULT 0,
                    rating_count INTEGER DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS reviews (
                    id TEXT PRIMARY KEY,
                    listing_id TEXT NOT NULL,
                    reviewer_id TEXT NOT NULL,
                    decision TEXT NOT NULL,
                    reason TEXT DEFAULT '',
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS subscriptions (
                    user_id TEXT NOT NULL,
                    listing_id TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    PRIMARY KEY (user_id, listing_id)
                );
                CREATE TABLE IF NOT EXISTS ratings (
                    user_id TEXT NOT NULL,
                    listing_id TEXT NOT NULL,
                    score INTEGER NOT NULL,
                    comment TEXT DEFAULT '',
                    created_at TEXT NOT NULL,
                    PRIMARY KEY (user_id, listing_id)
                );
                CREATE TABLE IF NOT EXISTS profiles (
                    agent_id TEXT PRIMARY KEY,
                    owner_id TEXT NOT NULL,
                    avatar_url TEXT DEFAULT '',
                    summary TEXT DEFAULT '',
                    rules TEXT DEFAULT '',
                    example_task TEXT DEFAULT '',
                    memory_enabled INTEGER DEFAULT 1,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS folders (
                    id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    name TEXT NOT NULL,
                    sort_order INTEGER DEFAULT 0,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS folder_items (
                    folder_id TEXT NOT NULL,
                    item_type TEXT NOT NULL,
                    item_id TEXT NOT NULL,
                    PRIMARY KEY (folder_id, item_type, item_id)
                );
                CREATE TABLE IF NOT EXISTS groups (
                    id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL,
                    owner_id TEXT NOT NULL,
                    name TEXT NOT NULL,
                    avatar_url TEXT DEFAULT '',
                    default_bot_id TEXT DEFAULT '',
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS group_members (
                    group_id TEXT NOT NULL,
                    member_type TEXT NOT NULL,
                    member_id TEXT NOT NULL,
                    display_name TEXT DEFAULT '',
                    PRIMARY KEY (group_id, member_type, member_id)
                );
                CREATE TABLE IF NOT EXISTS group_messages (
                    id TEXT PRIMARY KEY,
                    group_id TEXT NOT NULL,
                    sender_type TEXT NOT NULL,
                    sender_id TEXT NOT NULL,
                    sender_name TEXT NOT NULL,
                    content TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS threads (
                    id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    bot_a TEXT NOT NULL,
                    bot_b TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS thread_messages (
                    id TEXT PRIMARY KEY,
                    thread_id TEXT NOT NULL,
                    sender_bot_id TEXT NOT NULL,
                    content TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS preferences (
                    user_id TEXT NOT NULL,
                    agent_id TEXT NOT NULL,
                    content TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (user_id, agent_id)
                );
                CREATE TABLE IF NOT EXISTS templates (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    avatar_url TEXT DEFAULT '',
                    summary TEXT DEFAULT '',
                    system_prompt TEXT NOT NULL,
                    category TEXT DEFAULT '通用'
                );
                CREATE TABLE IF NOT EXISTS inbox (
                    id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    ref_id TEXT NOT NULL,
                    title TEXT NOT NULL,
                    preview TEXT DEFAULT '',
                    unread INTEGER DEFAULT 1,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS sidebar_state (
                    user_id TEXT NOT NULL,
                    item_type TEXT NOT NULL,
                    item_id TEXT NOT NULL,
                    pinned INTEGER DEFAULT 0,
                    hidden INTEGER DEFAULT 0,
                    pin_order INTEGER DEFAULT 0,
                    PRIMARY KEY (user_id, item_type, item_id)
                );
                CREATE TABLE IF NOT EXISTS handoffs (
                    id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    from_bot_id TEXT NOT NULL,
                    to_bot_id TEXT NOT NULL,
                    group_id TEXT DEFAULT '',
                    task TEXT NOT NULL,
                    reply TEXT DEFAULT '',
                    status TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                """
                )
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS sidebar_state (
                        user_id TEXT NOT NULL,
                        item_type TEXT NOT NULL,
                        item_id TEXT NOT NULL,
                        pinned INTEGER DEFAULT 0,
                        hidden INTEGER DEFAULT 0,
                        pin_order INTEGER DEFAULT 0,
                        PRIMARY KEY (user_id, item_type, item_id)
                    )
                    """
                )
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS handoffs (
                        id TEXT PRIMARY KEY,
                        user_id TEXT NOT NULL,
                        from_bot_id TEXT NOT NULL,
                        to_bot_id TEXT NOT NULL,
                        group_id TEXT DEFAULT '',
                        task TEXT NOT NULL,
                        reply TEXT DEFAULT '',
                        status TEXT NOT NULL,
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL
                    )
                    """
                )
                conn.commit()
            finally:
                conn.close()

    def execute(self, sql: str, args: tuple[Any, ...] = ()) -> None:
        with _LOCK:
            conn = self._connect()
            try:
                conn.execute(sql, args)
                conn.commit()
            finally:
                conn.close()

    def query(self, sql: str, args: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
        with _LOCK:
            conn = self._connect()
            try:
                rows = conn.execute(sql, args).fetchall()
            finally:
                conn.close()
        return [dict(row) for row in rows]

    def query_one(self, sql: str, args: tuple[Any, ...] = ()) -> dict[str, Any] | None:
        rows = self.query(sql, args)
        return rows[0] if rows else None

    def seed_if_empty(self) -> None:
        if self.query_one("SELECT id FROM users LIMIT 1"):
            self._seed_templates()
            return
        tenant_id = "tenant-default"
        now = _now()
        self.execute(
            "INSERT INTO tenants(id, name, created_at) VALUES (?, ?, ?)",
            (tenant_id, "默认租户", now),
        )
        users = [
            ("demo", "demo", "集团秘书长", "demo123", ["owner", "admin", "publisher", "reviewer", "user"]),
            ("admin", "admin", "广场管理员", "admin123", ["admin", "reviewer", "publisher", "user"]),
            ("alice", "alice", "体验用户", "alice123", ["user"]),
        ]
        for user_id, username, display, password, roles in users:
            self.execute(
                """
                INSERT INTO users(
                    id, tenant_id, username, display_name, password_hash,
                    roles, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    user_id,
                    tenant_id,
                    username,
                    display,
                    hash_password(password),
                    json.dumps(roles, ensure_ascii=False),
                    now,
                ),
            )
        self._seed_templates()

    def _seed_templates(self) -> None:
        if self.query_one("SELECT id FROM templates LIMIT 1"):
            return
        templates = [
            ("tpl-chief", "总协调", "负责拆解任务、协调其他 Bot，并汇总结果。", "你是总协调 Bot。先理解用户目标，必要时把工作分给其他助手，最后给出简洁结论。"),
            ("tpl-research", "调研", "搜集资料、对比方案并给出建议。", "你是调研 Bot。先给结论，再列出依据。不确定时明确说明。"),
            ("tpl-monitor", "监控", "盯进度、报异常、提醒下一步。", "你是监控 Bot。用短句汇报状态、风险和建议动作。"),
            ("tpl-doc", "文档", "整理纪要、方案和说明文档。", "你是文档 Bot。输出结构清楚、可直接转发的文稿。"),
            ("tpl-meeting", "会议", "准备议程、纪要和待办。", "你是会议 Bot。会前给议程，会后给纪要和待办。"),
        ]
        for item in templates:
            self.execute(
                """
                INSERT INTO templates(id, name, summary, system_prompt, category)
                VALUES (?, ?, ?, ?, ?)
                """,
                (item[0], item[1], item[2], item[3], "通用"),
            )

    def create_user(
        self,
        username: str,
        password: str,
        display_name: str,
        tenant_id: str = "tenant-default",
        roles: list[str] | None = None,
    ) -> dict[str, Any]:
        user_id = username
        self.execute(
            """
            INSERT INTO users(
                id, tenant_id, username, display_name, password_hash, roles, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                user_id,
                tenant_id,
                username,
                display_name or username,
                hash_password(password),
                json.dumps(roles or ["user"], ensure_ascii=False),
                _now(),
            ),
        )
        return self.get_user(user_id)  # type: ignore[return-value]

    def get_user(self, user_id: str) -> dict[str, Any] | None:
        row = self.query_one("SELECT * FROM users WHERE id = ?", (user_id,))
        return self._user_view(row) if row else None

    def get_user_by_username(self, username: str) -> dict[str, Any] | None:
        row = self.query_one("SELECT * FROM users WHERE username = ?", (username,))
        return self._user_view(row) if row else None

    def authenticate(self, username: str, password: str) -> dict[str, Any] | None:
        row = self.query_one("SELECT * FROM users WHERE username = ?", (username,))
        if not row or not verify_password(password, row["password_hash"]):
            return None
        token = new_token()
        self.execute(
            "INSERT INTO tokens(token, user_id, created_at) VALUES (?, ?, ?)",
            (token, row["id"], _now()),
        )
        user = self._user_view(row)
        user["token"] = token
        return user

    def user_by_token(self, token: str) -> dict[str, Any] | None:
        row = self.query_one(
            """
            SELECT users.* FROM tokens
            JOIN users ON users.id = tokens.user_id
            WHERE tokens.token = ?
            """,
            (token,),
        )
        return self._user_view(row) if row else None

    def _user_view(self, row: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": row["id"],
            "tenant_id": row["tenant_id"],
            "username": row["username"],
            "display_name": row["display_name"],
            "roles": json.loads(row["roles"] or "[]"),
            "avatar_url": row["avatar_url"] or "",
            "primary_bot_id": row["primary_bot_id"] or "",
        }

    def set_primary_bot(self, user_id: str, agent_id: str) -> None:
        self.execute(
            "UPDATE users SET primary_bot_id = ? WHERE id = ?",
            (agent_id, user_id),
        )

    def delete_thread(self, user_id: str, thread_id: str) -> bool:
        thread = self.query_one(
            "SELECT id FROM threads WHERE id = ? AND user_id = ?",
            (thread_id, user_id),
        )
        if not thread:
            return False
        self.execute("DELETE FROM thread_messages WHERE thread_id = ?", (thread_id,))
        self.execute(
            "DELETE FROM folder_items WHERE item_type = 'thread' AND item_id = ?",
            (thread_id,),
        )
        self.execute(
            "DELETE FROM sidebar_state WHERE user_id = ? AND item_type = 'thread' AND item_id = ?",
            (user_id, thread_id),
        )
        self.execute(
            "DELETE FROM inbox WHERE user_id = ? AND kind = 'thread' AND ref_id = ?",
            (user_id, thread_id),
        )
        self.execute("DELETE FROM threads WHERE id = ? AND user_id = ?", (thread_id, user_id))
        return True

    def purge_bot(self, user_id: str, agent_id: str) -> None:
        listing_ids = [
            row["id"]
            for row in self.query(
                "SELECT id FROM listings WHERE agent_id = ? AND owner_id = ?",
                (agent_id, user_id),
            )
        ]
        for listing_id in listing_ids:
            self.execute("DELETE FROM subscriptions WHERE listing_id = ?", (listing_id,))
            self.execute("DELETE FROM ratings WHERE listing_id = ?", (listing_id,))
            self.execute("DELETE FROM reviews WHERE listing_id = ?", (listing_id,))
        self.execute(
            "DELETE FROM listings WHERE agent_id = ? AND owner_id = ?",
            (agent_id, user_id),
        )
        self.execute("DELETE FROM profiles WHERE agent_id = ?", (agent_id,))
        self.execute("DELETE FROM preferences WHERE agent_id = ?", (agent_id,))
        self.execute(
            "DELETE FROM folder_items WHERE item_type = 'bot' AND item_id = ?",
            (agent_id,),
        )
        self.execute(
            "DELETE FROM sidebar_state WHERE user_id = ? AND item_type = 'bot' AND item_id = ?",
            (user_id, agent_id),
        )
        self.execute(
            "DELETE FROM inbox WHERE user_id = ? AND kind = 'bot' AND ref_id = ?",
            (user_id, agent_id),
        )

    def unique_folder_name(self, user_id: str, base: str) -> str:
        names = {
            str(row["name"])
            for row in self.query("SELECT name FROM folders WHERE user_id = ?", (user_id,))
        }
        if base not in names:
            return base
        index = 2
        while f"{base} {index}" in names:
            index += 1
        return f"{base} {index}"

    def next_folder_sort(self, user_id: str) -> int:
        row = self.query_one(
            "SELECT MAX(sort_order) AS max_sort FROM folders WHERE user_id = ?",
            (user_id,),
        )
        return int((row or {}).get("max_sort") or 0) + 1

    def list_sidebar(self, user_id: str) -> list[dict[str, Any]]:
        return self.query(
            "SELECT item_type, item_id, pinned, hidden, pin_order FROM sidebar_state WHERE user_id = ?",
            (user_id,),
        )

    def upsert_sidebar(
        self,
        user_id: str,
        item_type: str,
        item_id: str,
        *,
        pinned: int | None = None,
        hidden: int | None = None,
    ) -> dict[str, Any]:
        current = self.query_one(
            """
            SELECT * FROM sidebar_state
            WHERE user_id = ? AND item_type = ? AND item_id = ?
            """,
            (user_id, item_type, item_id),
        ) or {"pinned": 0, "hidden": 0, "pin_order": 0}
        next_pinned = current["pinned"] if pinned is None else int(pinned)
        next_hidden = current["hidden"] if hidden is None else int(hidden)
        pin_order = int(current.get("pin_order") or 0)
        if pinned == 1 and not current.get("pinned"):
            row = self.query_one(
                "SELECT MAX(pin_order) AS max_pin FROM sidebar_state WHERE user_id = ?",
                (user_id,),
            )
            pin_order = int((row or {}).get("max_pin") or 0) + 1
        if pinned == 0:
            pin_order = 0
        self.execute(
            """
            INSERT INTO sidebar_state(user_id, item_type, item_id, pinned, hidden, pin_order)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(user_id, item_type, item_id) DO UPDATE SET
                pinned = excluded.pinned,
                hidden = excluded.hidden,
                pin_order = excluded.pin_order
            """,
            (user_id, item_type, item_id, next_pinned, next_hidden, pin_order),
        )
        return self.query_one(
            """
            SELECT item_type, item_id, pinned, hidden, pin_order FROM sidebar_state
            WHERE user_id = ? AND item_type = ? AND item_id = ?
            """,
            (user_id, item_type, item_id),
        ) or {}

    def move_folder_item(
        self,
        user_id: str,
        item_type: str,
        item_id: str,
        folder_id: str | None,
    ) -> None:
        self.execute(
            """
            DELETE FROM folder_items
            WHERE item_type = ? AND item_id = ?
              AND folder_id IN (SELECT id FROM folders WHERE user_id = ?)
            """,
            (item_type, item_id, user_id),
        )
        if folder_id:
            self.execute(
                """
                INSERT OR IGNORE INTO folder_items(folder_id, item_type, item_id)
                VALUES (?, ?, ?)
                """,
                (folder_id, item_type, item_id),
            )

    def reorder_folder(self, user_id: str, folder_id: str, direction: str) -> None:
        folders = self.query(
            "SELECT id FROM folders WHERE user_id = ? ORDER BY sort_order, created_at",
            (user_id,),
        )
        ids = [row["id"] for row in folders]
        if folder_id not in ids:
            return
        index = ids.index(folder_id)
        swap = index - 1 if direction == "up" else index + 1
        if swap < 0 or swap >= len(ids):
            return
        ids[index], ids[swap] = ids[swap], ids[index]
        for order, item_id in enumerate(ids):
            self.execute(
                "UPDATE folders SET sort_order = ? WHERE id = ? AND user_id = ?",
                (order, item_id, user_id),
            )

    def dedupe_user_library(self, user_id: str) -> None:
        folders = self.query(
            "SELECT * FROM folders WHERE user_id = ? ORDER BY created_at",
            (user_id,),
        )
        kept: dict[str, str] = {}
        for folder in folders:
            name = str(folder.get("name") or "")
            if name not in kept:
                kept[name] = folder["id"]
                continue
            keep_id = kept[name]
            items = self.query(
                "SELECT item_type, item_id FROM folder_items WHERE folder_id = ?",
                (folder["id"],),
            )
            for item in items:
                self.execute(
                    """
                    INSERT OR IGNORE INTO folder_items(folder_id, item_type, item_id)
                    VALUES (?, ?, ?)
                    """,
                    (keep_id, item["item_type"], item["item_id"]),
                )
            self.execute("DELETE FROM folder_items WHERE folder_id = ?", (folder["id"],))
            self.execute("DELETE FROM folders WHERE id = ?", (folder["id"],))
        groups = self.query(
            "SELECT * FROM groups WHERE owner_id = ? ORDER BY created_at DESC",
            (user_id,),
        )
        seen: set[str] = set()
        for group in groups:
            name = str(group.get("name") or "")
            if name not in seen:
                seen.add(name)
                continue
            group_id = group["id"]
            self.execute("DELETE FROM group_messages WHERE group_id = ?", (group_id,))
            self.execute("DELETE FROM group_members WHERE group_id = ?", (group_id,))
            self.execute("DELETE FROM folder_items WHERE item_type = 'group' AND item_id = ?", (group_id,))
            self.execute("DELETE FROM inbox WHERE kind = 'group' AND ref_id = ?", (group_id,))
            self.execute("DELETE FROM groups WHERE id = ?", (group_id,))

    def upsert_profile(self, agent_id: str, owner_id: str, **fields: Any) -> dict[str, Any]:
        current = self.query_one("SELECT * FROM profiles WHERE agent_id = ?", (agent_id,))
        data = {
            "avatar_url": "",
            "summary": "",
            "rules": "",
            "example_task": "",
            "memory_enabled": 1,
        }
        if current:
            data.update(current)
        data.update({k: v for k, v in fields.items() if v is not None})
        self.execute(
            """
            INSERT INTO profiles(
                agent_id, owner_id, avatar_url, summary, rules, example_task,
                memory_enabled, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(agent_id) DO UPDATE SET
                avatar_url = excluded.avatar_url,
                summary = excluded.summary,
                rules = excluded.rules,
                example_task = excluded.example_task,
                memory_enabled = excluded.memory_enabled,
                updated_at = excluded.updated_at
            """,
            (
                agent_id,
                owner_id,
                data.get("avatar_url") or "",
                data.get("summary") or "",
                data.get("rules") or "",
                data.get("example_task") or "",
                int(data.get("memory_enabled", 1)),
                _now(),
            ),
        )
        return self.query_one("SELECT * FROM profiles WHERE agent_id = ?", (agent_id,)) or {}

    def get_profile(self, agent_id: str) -> dict[str, Any]:
        return self.query_one("SELECT * FROM profiles WHERE agent_id = ?", (agent_id,)) or {
            "agent_id": agent_id,
            "avatar_url": "",
            "summary": "",
            "rules": "",
            "example_task": "",
            "memory_enabled": 1,
        }
