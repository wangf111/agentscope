# -*- coding: utf-8 -*-
"""Bot workspace helpers: uploads, artifacts, role skills and official memory."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

WORKSPACES = Path(__file__).resolve().parents[1] / "agent_service" / "workspaces"
INTERNAL_DIRS = {"Memory", "skills", ".mcp", ".git", "__pycache__"}
OVERLAY_MEMORY_FILES = {"role.md", "feedback_runtime.md"}
MEMORY_INDEX_LINE = re.compile(r"^\s*-\s*\[[^\]]+\]\(([^)]+\.md)\)")

SKILL_PACKS: dict[str, dict[str, str]] = {
    "meeting-minutes": {
        "name": "meeting-minutes",
        "description": "把会议材料整理成议程、纪要和待办，并写出可打开的文件。",
        "body": """# 会议纪要技能

适用：用户给出会议材料、录音整理稿或口头要求，需要议程、纪要或待办。

步骤：
1. 先读取工作区 `inbox/` 里的材料。
2. 产出必须写入 `outbox/`，至少包含结论、决议、待办、负责人和截止时间。
3. 回复里先给结论，再给出产物路径，例如 `outbox/会议待办.md`。
4. 不要只在聊天里描述“可以怎么写”。
""",
    },
    "research-brief": {
        "name": "research-brief",
        "description": "根据材料和问题做调研对比，输出结论先行的简报文件。",
        "body": """# 调研简报技能

适用：用户要求搜集、对比、核验或形成建议。

步骤：
1. 先读取 `inbox/` 中的材料，缺材料就明确缺口。
2. 把结论、依据、分歧和建议写入 `outbox/调研简报.md`。
3. 不确定的内容单独标明，不要编造来源。
4. 回复先给结论，并给出产物路径。
""",
    },
    "doc-draft": {
        "name": "doc-draft",
        "description": "把零散材料整理成可直接转发的文稿，并保存到工作区。",
        "body": """# 文稿起草技能

适用：纪要、方案、说明、通知等需要成稿的任务。

步骤：
1. 读取 `inbox/` 材料，确认读者和用途。
2. 成稿写入 `outbox/`，文件名要能看出用途。
3. 回复先给文档用途和路径，不要只贴一大段无法验收的草稿。
""",
    },
    "chief-dispatch": {
        "name": "chief-dispatch",
        "description": "拆解任务、协调其他 Bot，并把汇总结果写成可验收文件。",
        "body": """# 总协调技能

适用：主 Bot 或总协调 Bot 接到需要拆解、派活、汇总的任务。

步骤：
1. 先判断自己能否独立完成；需要专业 Bot 时调用 plaza_handoff。
2. 汇总结果写入 `outbox/任务汇总.md`。
3. 回复先给结论，再说明谁做了什么、产物在哪。
""",
    },
    "task-delivery": {
        "name": "task-delivery",
        "description": "把用户任务做成工作区里可打开的交付文件。",
        "body": """# 任务交付技能

适用：任何需要产出文件、清单、表格或说明的任务。

步骤：
1. 先看 `inbox/` 有没有输入文件。
2. 能写成文件的结果一律写入 `outbox/`。
3. 回复先给结论，再给出产物路径。
4. 工作区以外的路径不要读写。
""",
    },
}


def workspace_dir(agent_id: str) -> Path:
    return WORKSPACES / agent_id


def safe_filename(name: str) -> str:
    raw = str(name or "").strip()
    if not raw or ".." in raw or "/" in raw or "\\" in raw:
        raise ValueError("文件名不合法")
    cleaned = Path(raw).name.strip()
    if not cleaned or cleaned in {".", ".."}:
        raise ValueError("文件名不合法")
    return cleaned


def prepare_workspace(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    (root / "inbox").mkdir(exist_ok=True)
    (root / "outbox").mkdir(exist_ok=True)


def save_upload(root: Path, filename: str, data: bytes) -> dict[str, Any]:
    prepare_workspace(root)
    name = safe_filename(filename)
    path = root / "inbox" / name
    path.write_bytes(data)
    return {"name": name, "path": f"inbox/{name}", "size": len(data)}


def safe_artifact_path(root: Path, relative: str) -> Path:
    target = (root / relative).resolve()
    base = root.resolve()
    if target != base and base not in target.parents:
        raise ValueError("只能访问当前 Bot 工作区里的文件")
    relative_parts = Path(relative).parts
    if relative_parts and relative_parts[0] in INTERNAL_DIRS:
        raise ValueError("不能访问内部目录")
    return target


def list_artifacts(root: Path) -> list[dict[str, Any]]:
    prepare_workspace(root)
    items: list[dict[str, Any]] = []
    for folder in ("inbox", "outbox"):
        base = root / folder
        if not base.exists():
            continue
        for path in sorted(base.rglob("*")):
            if not path.is_file():
                continue
            items.append(
                {
                    "name": path.name,
                    "path": path.relative_to(root).as_posix(),
                    "kind": folder,
                    "size": path.stat().st_size,
                    "updated_at": path.stat().st_mtime,
                }
            )
    return items


def skill_pack_for_bot(name: str, summary: str = "") -> list[dict[str, str]]:
    text = f"{name} {summary}"
    if "会议" in text:
        keys = ["meeting-minutes", "task-delivery"]
    elif "调研" in text:
        keys = ["research-brief", "task-delivery"]
    elif "文档" in text:
        keys = ["doc-draft", "task-delivery"]
    elif "秘书" in text or "协调" in text or "主 Bot" in text:
        keys = ["chief-dispatch", "task-delivery"]
    else:
        keys = ["task-delivery"]
    return [SKILL_PACKS[key] for key in keys]


ROLE_PROFILES: dict[str, dict[str, str]] = {
    "调研": {
        "title": "调研 Bot",
        "duty": "搜集资料、对比方案、核验依据，并给出可执行建议。",
        "prompt": (
            "你是调研 Bot。先给结论，再列出依据、分歧和建议。"
            "不确定时明确说明，不要编造来源。"
            "对比结果写入 outbox/调研简报.md，回复里给出产物路径。"
        ),
    },
    "文档": {
        "title": "文档 Bot",
        "duty": "把零散材料整理成可直接转发的纪要、方案和说明。",
        "prompt": (
            "你是文档 Bot。输出结构清楚、可直接转发的文稿。"
            "成稿写入 outbox/，回复先说明文档用途和路径。"
        ),
    },
    "会议": {
        "title": "会议 Bot",
        "duty": "准备议程，会后整理纪要、决议和待办。",
        "prompt": (
            "你是会议 Bot。会前给议程，会后给纪要和待办。"
            "待办必须包含负责人、截止时间和产物路径，文件写入 outbox/。"
        ),
    },
    "总协调": {
        "title": "总协调 Bot",
        "duty": "拆解任务、协调其他 Bot，并汇总可验收结果。",
        "prompt": (
            "你是总协调 Bot。先理解目标，必要时把工作分给其他助手，最后给出简洁结论。"
            "汇总结果写入 outbox/任务汇总.md。"
        ),
    },
    "监控": {
        "title": "监控 Bot",
        "duty": "盯进度、报异常、提醒下一步。",
        "prompt": "你是监控 Bot。用短句汇报状态、风险和建议动作。需要落盘的结果写入 outbox/。",
    },
}


def role_key(name: str, summary: str = "") -> str:
    text = f"{name} {summary}"
    if "会议" in text:
        return "会议"
    if "调研" in text:
        return "调研"
    if "文档" in text:
        return "文档"
    if "监控" in text:
        return "监控"
    if "秘书" in text or "协调" in text or "主 Bot" in text:
        return "总协调"
    return ""


def role_system_prompt(name: str, summary: str = "", fallback: str = "") -> str:
    profile = ROLE_PROFILES.get(role_key(name, summary))
    if profile:
        return profile["prompt"]
    return fallback or f"你是{name}。先给结论，交付文件写入 outbox/。"


def _memory_frontmatter(path: Path) -> dict[str, str]:
    text = path.read_text(encoding="utf-8")
    if not text.startswith("---"):
        return {}
    end = text.find("\n---", 3)
    if end < 0:
        return {}
    data: dict[str, str] = {}
    for line in text[3:end].splitlines():
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        data[key.strip()] = value.strip()
    return data


def _official_index_line(path: Path, existing: dict[str, str]) -> str:
    kept = existing.get(path.name)
    if kept:
        return kept
    header = _memory_frontmatter(path)
    title = header.get("name") or path.stem
    hook = header.get("description") or title
    return f"- [{title}]({path.name}) — {hook}"


def initialize_memory(root: Path) -> None:
    """Keep Memory/ in the official AgenticMemoryMiddleware layout."""
    memory_dir = root / "Memory"
    memory_dir.mkdir(parents=True, exist_ok=True)
    for name in OVERLAY_MEMORY_FILES:
        overlay = memory_dir / name
        if overlay.exists():
            overlay.unlink()
    index = memory_dir / "MEMORY.md"
    existing: dict[str, str] = {}
    if index.exists():
        for line in index.read_text(encoding="utf-8").splitlines():
            match = MEMORY_INDEX_LINE.match(line)
            if match:
                existing[Path(match.group(1)).name] = line.strip()
    pointers = [
        _official_index_line(path, existing)
        for path in sorted(memory_dir.glob("*.md"))
        if path.name != "MEMORY.md"
    ]
    index.write_text(("\n".join(pointers) + "\n") if pointers else "", encoding="utf-8")


def initialize_bot(root: Path, agent_id: str, name: str, summary: str = "") -> dict[str, Any]:
    prepare_workspace(root)
    skills = seed_skills(root, agent_id, name, summary)
    initialize_memory(root)
    return {"skills": skills, "memory": "Memory/MEMORY.md"}


def seed_skills(root: Path, agent_id: str, name: str, summary: str = "") -> list[str]:
    prepare_workspace(root)
    dest_root = root / "skills" / agent_id
    dest_root.mkdir(parents=True, exist_ok=True)
    installed: list[str] = []
    for pack in skill_pack_for_bot(name, summary):
        dest = dest_root / pack["name"]
        dest.mkdir(parents=True, exist_ok=True)
        content = (
            "---\n"
            f"name: {pack['name']}\n"
            f"description: {pack['description']}\n"
            "---\n\n"
            f"{pack['body'].strip()}\n"
        )
        (dest / "SKILL.md").write_text(content, encoding="utf-8")
        installed.append(pack["name"])
    return installed


def execution_prompt(workdir: str) -> str:
    return (
        f"你的工作区是 `{workdir}`。\n"
        "用户上传的文件在 `inbox/`，交付文件必须写到 `outbox/`。\n"
        "先读取输入，再动手生成可打开的产物，不要只给口头建议。\n"
        "回复先给结论，并写明产物路径。不要读写工作区以外的路径。\n"
        "有对应技能时先按技能步骤执行。"
    )
