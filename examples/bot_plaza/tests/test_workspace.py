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
    should_record_memory,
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

    def test_initialize_bot_writes_role_memory_and_skills(self) -> None:
        result = initialize_bot(self.root, "agent-research", "调研", "搜集资料、对比方案并给出建议。")
        self.assertIn("research-brief", result["skills"])
        memory = (self.root / "Memory" / "MEMORY.md").read_text(encoding="utf-8")
        role = (self.root / "Memory" / "role.md").read_text(encoding="utf-8")
        self.assertIn("role.md", memory)
        self.assertIn("调研", role)
        self.assertIn("research-brief", role)
        self.assertTrue((self.root / "inbox").exists())
        self.assertTrue((self.root / "outbox").exists())

    def test_initialize_bot_keeps_existing_memory(self) -> None:
        memory_dir = self.root / "Memory"
        memory_dir.mkdir()
        (memory_dir / "MEMORY.md").write_text("# 长期记忆\n- 已有偏好\n", encoding="utf-8")
        initialize_bot(self.root, "agent-doc", "文档", "整理纪要、方案和说明文档。")
        memory = (memory_dir / "MEMORY.md").read_text(encoding="utf-8")
        self.assertIn("已有偏好", memory)
        self.assertTrue((memory_dir / "role.md").exists())

    def test_role_system_prompt_is_more_than_one_line(self) -> None:
        prompt = role_system_prompt("调研", "搜集资料、对比方案并给出建议。", "你是调研 Bot。")
        self.assertIn("调研", prompt)
        self.assertIn("outbox", prompt)
        self.assertGreater(len(prompt), 40)

    def test_memory_records_reusable_feedback_only(self) -> None:
        self.assertTrue(should_record_memory("以后回复先给结论", "已记住"))
        self.assertTrue(should_record_memory("不要再写那么长", "好"))
        self.assertFalse(should_record_memory("你们好", "你好，我在。"))
        self.assertFalse(should_record_memory("1+1等于几", "2"))
        self.assertFalse(should_record_memory("请读取纪要，回复先给结论", "已完成"))


if __name__ == "__main__":
    unittest.main()
