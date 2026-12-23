# -*- coding: utf-8 -*-
"""Unit tests for bot workspace uploads, artifacts, skills and memory."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bot_plaza.workspace import (  # noqa: E402
    initialize_bot,
    list_artifacts,
    role_system_prompt,
    save_upload,
    seed_skills,
    skill_pack_for_bot,
)


class WorkspaceTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_save_upload_lands_in_inbox(self) -> None:
        saved = save_upload(self.root, "会议纪要.md", "讨论了排期和负责人。".encode("utf-8"))
        self.assertEqual(saved["path"], "inbox/会议纪要.md")
        self.assertEqual(
            (self.root / "inbox" / "会议纪要.md").read_text(encoding="utf-8"),
            "讨论了排期和负责人。",
        )

    def test_save_upload_rejects_path_escape(self) -> None:
        with self.assertRaises(ValueError):
            save_upload(self.root, "../secret.txt", b"nope")

    def test_list_artifacts_skips_internal_dirs(self) -> None:
        (self.root / "inbox").mkdir()
        (self.root / "outbox").mkdir()
        (self.root / "Memory").mkdir()
        (self.root / "skills").mkdir()
        (self.root / "inbox" / "input.md").write_text("in", encoding="utf-8")
        (self.root / "outbox" / "待办.md").write_text("out", encoding="utf-8")
        (self.root / "Memory" / "MEMORY.md").write_text("mem", encoding="utf-8")
        names = {item["path"] for item in list_artifacts(self.root)}
        self.assertEqual(names, {"inbox/input.md", "outbox/待办.md"})

    def test_seed_skills_installs_role_skill(self) -> None:
        installed = seed_skills(self.root, "agent-meeting", "会议", "准备议程、纪要和待办。")
        self.assertIn("meeting-minutes", installed)
        skill_md = self.root / "skills" / "agent-meeting" / "meeting-minutes" / "SKILL.md"
        self.assertTrue(skill_md.exists())
        text = skill_md.read_text(encoding="utf-8")
        self.assertIn("name: meeting-minutes", text)
        self.assertIn("description:", text)

    def test_skill_pack_for_research_bot(self) -> None:
        packs = skill_pack_for_bot("调研助手", "搜集资料、对比方案并给出建议。")
        self.assertEqual(packs[0]["name"], "research-brief")

    def test_initialize_bot_creates_official_memory_index_only(self) -> None:
        result = initialize_bot(self.root, "agent-research", "调研", "搜集资料、对比方案并给出建议。")
        self.assertIn("research-brief", result["skills"])
        memory_dir = self.root / "Memory"
        self.assertTrue((memory_dir / "MEMORY.md").exists())
        self.assertFalse((memory_dir / "role.md").exists())
        self.assertFalse((memory_dir / "feedback_runtime.md").exists())
        memory = (memory_dir / "MEMORY.md").read_text(encoding="utf-8")
        self.assertNotIn("role.md", memory)
        self.assertNotIn("用户：", memory)
        self.assertTrue((self.root / "inbox").exists())
        self.assertTrue((self.root / "outbox").exists())

    def test_initialize_bot_keeps_official_topic_files_and_strips_overlay_memory(self) -> None:
        memory_dir = self.root / "Memory"
        memory_dir.mkdir()
        (memory_dir / "MEMORY.md").write_text(
            "# 长期记忆\n"
            "- [回复先给结论](feedback_response_style.md) — 组织回复前先读取。\n"
            "- [岗位手册](role.md) — 本 Bot 的职责。\n"
            "- 用户：你们好\n"
            "  Bot：你好，我在。\n",
            encoding="utf-8",
        )
        (memory_dir / "role.md").write_text("岗位手册", encoding="utf-8")
        (memory_dir / "feedback_runtime.md").write_text("运行反馈", encoding="utf-8")
        (memory_dir / "feedback_response_style.md").write_text(
            "---\nname: 回复先给结论\ntype: feedback\n---\n先给结论。\n",
            encoding="utf-8",
        )
        initialize_bot(self.root, "agent-doc", "文档", "整理纪要、方案和说明文档。")
        memory = (memory_dir / "MEMORY.md").read_text(encoding="utf-8")
        self.assertIn("feedback_response_style.md", memory)
        self.assertNotIn("role.md", memory)
        self.assertNotIn("用户：", memory)
        self.assertFalse((memory_dir / "role.md").exists())
        self.assertFalse((memory_dir / "feedback_runtime.md").exists())
        self.assertTrue((memory_dir / "feedback_response_style.md").exists())

    def test_role_system_prompt_is_more_than_one_line(self) -> None:
        prompt = role_system_prompt("调研", "搜集资料、对比方案并给出建议。", "你是调研 Bot。")
        self.assertIn("调研", prompt)
        self.assertIn("outbox", prompt)
        self.assertGreater(len(prompt), 40)


if __name__ == "__main__":
    unittest.main()
