# -*- coding: utf-8 -*-
"""HTTP smoke tests against a running local plaza service."""
from __future__ import annotations

import json
import os
import unittest
import urllib.error
import urllib.request

BASE = os.getenv("BOT_PLAZA_BASE", "http://127.0.0.1:8000")


def _call(path: str, method: str = "GET", body: dict | None = None, token: str = "") -> dict:
    data = None if body is None else json.dumps(body).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(BASE + path, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=20) as resp:
        raw = resp.read().decode("utf-8")
        return json.loads(raw) if raw else {}


@unittest.skipUnless(os.getenv("BOT_PLAZA_LIVE") == "1", "live service required")
class PlazaApiLiveTest(unittest.TestCase):
    def test_login_home_folder_group_preference(self) -> None:
        user = _call("/bot-plaza/auth/login", "POST", {"username": "demo", "password": "demo123"})
        token = user["token"]
        home = _call("/bot-plaza/home", token=token)
        self.assertTrue(home["primary_bot_id"])
        folder = _call("/bot-plaza/folders", "POST", {"name": "开大公司"}, token)
        self.assertTrue(folder["id"])
        group = _call(
            "/bot-plaza/groups",
            "POST",
            {
                "name": "接口测试群",
                "member_bot_ids": [home["primary_bot_id"]],
                "default_bot_id": home["primary_bot_id"],
            },
            token,
        )
        self.assertGreaterEqual(len(group["members"]), 2)
        pref = _call(
            f"/bot-plaza/bots/{home['primary_bot_id']}/preference",
            "POST",
            {"content": "以后先给结论"},
            token,
        )
        self.assertIn("先给结论", pref["content"])
        posted = _call(
            f"/bot-plaza/groups/{group['group']['id']}/messages",
            "POST",
            {"content": "同步一下今天的安排"},
            token,
        )
        self.assertTrue(any(item["content"] == "同步一下今天的安排" for item in posted["messages"]))
        names = {item["display_name"] for item in posted["members"] if item["member_type"] == "bot"}
        self.assertTrue(names)
        self.assertFalse(any(len(name) == 32 and name.isalnum() for name in names))
        detail = _call(f"/bot-plaza/bots/{home['primary_bot_id']}", token=token)
        self.assertIn("memory", detail)
        listings = _call("/bot-plaza/listings", token=token)
        if listings.get("items"):
            listing_id = listings["items"][0]["id"]
            _call(f"/bot-plaza/listings/{listing_id}/subscribe", "POST", {}, token)
            _call(f"/bot-plaza/listings/{listing_id}/unsubscribe", "POST", {}, token)
        first = _call(
            "/bot-plaza/listings",
            "POST",
            {"agent_id": home["primary_bot_id"], "name": "集团秘书长", "summary": "默认主 Bot"},
            token,
        )
        second = _call(
            "/bot-plaza/listings",
            "POST",
            {"agent_id": home["primary_bot_id"], "name": "集团秘书长", "summary": "默认主 Bot"},
            token,
        )
        self.assertEqual(first["id"], second["id"])
        alice = _call("/bot-plaza/auth/login", "POST", {"username": "alice", "password": "alice123"})
        alice_home = _call("/bot-plaza/home", token=alice["token"])
        subscribed = [item for item in alice_home["bots"] if item.get("subscribed")]
        self.assertTrue(subscribed)
        self.assertTrue(all(item["owner_id"] != "alice" for item in subscribed))
        with self.assertRaises(urllib.error.HTTPError) as blocked:
            _call(f"/bot-plaza/bots/{home['primary_bot_id']}", "DELETE", token=token)
        self.assertEqual(blocked.exception.code, 400)
        still_home = _call("/bot-plaza/home", token=token)
        self.assertEqual(still_home["primary_bot_id"], home["primary_bot_id"])
        extra_bot = next(
            (item["agent_id"] for item in home["bots"] if item["agent_id"] != home["primary_bot_id"]),
            "",
        )
        if extra_bot:
            updated = _call(
                f"/bot-plaza/groups/{group['group']['id']}/members",
                "POST",
                {"member_bot_ids": [extra_bot]},
                token,
            )
            self.assertTrue(any(item["member_id"] == extra_bot for item in updated["members"]))
        home_after = _call("/bot-plaza/home", token=token)
        self.assertTrue(any(item["kind"] == "group" for item in home_after.get("inbox") or []))
        with self.assertRaises(urllib.error.HTTPError):
            _call("/bot-plaza/home")
