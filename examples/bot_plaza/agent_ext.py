# -*- coding: utf-8 -*-
"""Agent middleware and tools for plaza bots."""
from __future__ import annotations

from pathlib import Path
from typing import Any, AsyncGenerator, Awaitable, Callable

from agentscope.middleware import MiddlewareBase
from agentscope.message import Msg
from agentscope.permission import PermissionBehavior, PermissionDecision
from agentscope.tool import FunctionTool, ToolBase
from agentscope.workspace import WorkspaceBase

from .runtime import ensure_agent, ensure_session
from .store import PlazaStore, _id, _now

_APP: Any = None
_ALLOW = PermissionDecision(
    behavior=PermissionBehavior.ALLOW,
    message="广场协作工具已授权",
)
_TURN_CONTEXT: dict[str, dict[str, Any]] = {}


def bind_plaza_app(app: Any) -> None:
    global _APP
    _APP = app


def set_turn_context(key: str, **values: Any) -> None:
    current = dict(_TURN_CONTEXT.get(key) or {})
    current.update(values)
    _TURN_CONTEXT[key] = current


def get_turn_context(key: str) -> dict[str, Any]:
    return dict(_TURN_CONTEXT.get(key) or {})


def clear_turn_context(key: str) -> None:
    _TURN_CONTEXT.pop(key, None)

MiddlewareFactory = Callable[..., Awaitable[list[MiddlewareBase]]]
ToolFactory = Callable[..., Awaitable[list[ToolBase]]]


class BotPreferenceMiddleware(MiddlewareBase):
    """Append remembered user preferences to the system prompt."""

    def __init__(
        self,
        store: PlazaStore,
        user_id: str,
        agent_id: str,
        workdir: str = "",
    ) -> None:
        self._store = store
        self._user_id = user_id
        self._agent_id = agent_id
        self._workdir = workdir

    async def on_system_prompt(self, agent: Any, current_prompt: str) -> str:
        del agent
        row = self._store.query_one(
            "SELECT content FROM preferences WHERE user_id = ? AND agent_id = ?",
            (self._user_id, self._agent_id),
        )
        profile = self._store.get_profile(self._agent_id)
        extra = []
        if self._workdir:
            from .workspace import execution_prompt

            extra.append(execution_prompt(self._workdir))
        if profile.get("rules"):
            extra.append("沟通规则：\n" + str(profile["rules"]))
        if row and row.get("content"):
            extra.append("用户偏好与纠错：\n" + str(row["content"]))
        user = self._store.get_user(self._user_id)
        extra.append(
            "你可以使用广场工具：plaza_list_templates、plaza_create_bot、"
            "plaza_create_group、plaza_handoff、plaza_start_thread。"
            "需要其他 Bot 做事时，调用 plaza_handoff 把任务派给对方；"
            "对方完成后会把结果回给你。群聊里优先在群内协作。",
        )
        context = get_turn_context(self._agent_id)
        if context.get("group_name"):
            extra.append(
                f"你正在工作群「{context['group_name']}」中。"
                f"成员：{context.get('member_names') or '未知'}。"
                "请直接在群里回复。需要其他成员处理时，调用 plaza_handoff，"
                "不要让用户自己去转发。",
            )
        if user and user.get("primary_bot_id") == self._agent_id:
            extra.append(
                "你是该用户的主 Bot。可以建议创建分组、群聊或其他 Bot，"
                "但真正执行前要确认用户意图。回复先给结论。",
            )
        if not extra:
            return current_prompt
        block = "\n\n".join(extra)
        if block in current_prompt:
            return current_prompt
        return f"{current_prompt.rstrip()}\n\n{block}"


class BotMemoryMiddleware(MiddlewareBase):
    """Persist a short durable note after each bot reply."""

    def __init__(self, workdir: str) -> None:
        self._memory_dir = Path(workdir) / "Memory"

    async def on_reply(
        self,
        agent: Any,
        input_kwargs: dict,
        next_handler: Callable[..., AsyncGenerator],
    ) -> AsyncGenerator:
        user_text = _inputs_text(input_kwargs.get("inputs"))
        reply_text = ""
        pre_ids = {
            msg.id
            for msg in getattr(getattr(agent, "state", None), "context", []) or []
            if isinstance(msg, Msg)
        }
        try:
            async for item in next_handler(**input_kwargs):
                text = ""
                if isinstance(item, Msg):
                    text = item.get_text_content() or ""
                elif hasattr(item, "get_text_content"):
                    text = item.get_text_content() or ""
                if text and "waiting for your permission" not in text.lower():
                    reply_text = text
                yield item
        finally:
            if not reply_text:
                reply_text = _latest_assistant_text(agent, pre_ids)
            if reply_text:
                self._append(user_text, reply_text)

    def _append(self, user_text: str, reply_text: str) -> None:
        from .workspace import should_record_memory

        if not should_record_memory(user_text, reply_text):
            return
        self._memory_dir.mkdir(parents=True, exist_ok=True)
        path = self._memory_dir / "feedback_runtime.md"
        previous = path.read_text(encoding="utf-8") if path.exists() else (
            "---\n"
            "name: 运行反馈\n"
            "description: 用户明确给出的偏好和纠错，回复前如未在上下文中出现应先读取。\n"
            "type: feedback\n"
            "---\n"
        )
        note = (
            f"\n- 用户要求：{(user_text or '（无）')[:160]}\n"
            f"  当时回复：{(reply_text or '（无）')[:160]}\n"
        )
        path.write_text(previous.rstrip() + note + "\n", encoding="utf-8")
        index = self._memory_dir / "MEMORY.md"
        current = index.read_text(encoding="utf-8") if index.exists() else "# 长期记忆\n"
        pointer = "- [运行反馈](feedback_runtime.md) — 用户明确偏好和纠错，回复前读取。\n"
        if pointer not in current:
            index.write_text(current.rstrip() + "\n" + pointer, encoding="utf-8")


def build_bot_middleware_factory(
    store: PlazaStore,
    inner: MiddlewareFactory | None = None,
) -> MiddlewareFactory:
    """Append plaza preference middleware to the existing factory."""

    async def factory(
        user_id: str,
        agent_id: str,
        session_id: str,
        workspace: WorkspaceBase | None = None,
    ) -> list[MiddlewareBase]:
        middlewares: list[MiddlewareBase] = []
        if inner is not None:
            try:
                produced = inner(user_id, agent_id, session_id, workspace)
            except TypeError:
                produced = inner(user_id, agent_id, session_id)
            middlewares.extend(await produced)
        workdir = str(workspace.workdir) if workspace is not None else ""
        middlewares.append(BotPreferenceMiddleware(store, user_id, agent_id, workdir))
        if workspace is not None:
            middlewares.append(BotMemoryMiddleware(workdir))
        return middlewares

    return factory


def build_bot_tool_factory(store: PlazaStore) -> ToolFactory:
    """Give every plaza bot tools to create bots, groups and threads."""

    async def factory(
        user_id: str,
        agent_id: str,
        session_id: str,
    ) -> list[ToolBase]:
        # session_id is kept for plaza_handoff

        async def plaza_list_templates() -> str:
            """列出可用来创建新 Bot 的模板。"""
            rows = store.query("SELECT id, name, summary FROM templates")
            return "\n".join(
                f"{row['id']} | {row['name']} | {row['summary']}" for row in rows
            ) or "暂无模板"

        async def plaza_create_bot(template_id: str, name: str = "") -> str:
            """按模板创建一个新的 Bot。

            Args:
                template_id: 模板 ID，例如 tpl-research。
                name: 新 Bot 的名称，留空则使用模板名。
            """
            if _APP is None:
                return "广场服务尚未就绪"
            template = store.query_one(
                "SELECT * FROM templates WHERE id = ?",
                (template_id,),
            )
            if not template:
                return "模板不存在"
            bot_name = name or template["name"]
            from .workspace import role_system_prompt

            new_id = await ensure_agent(
                _APP.state.storage,
                user_id,
                bot_name,
                role_system_prompt(
                    bot_name,
                    template.get("summary") or "",
                    template["system_prompt"],
                ),
            )
            store.upsert_profile(
                new_id,
                user_id,
                summary=template["summary"],
                avatar_url=template.get("avatar_url") or "",
            )
            await ensure_session(_APP, user_id, new_id, bot_name)
            return f"已创建 Bot {bot_name}，ID 为 {new_id}"

        async def plaza_create_group(name: str, member_bot_ids: str = "") -> str:
            """创建一个工作群，并把指定 Bot 拉进去。

            Args:
                name: 群名称。
                member_bot_ids: 逗号分隔的 Bot ID，留空则拉入当前 Bot。
            """
            bot_ids = [item.strip() for item in member_bot_ids.split(",") if item.strip()]
            if agent_id not in bot_ids:
                bot_ids.insert(0, agent_id)
            group_id = _id()
            user = store.get_user(user_id) or {}
            store.execute(
                """
                INSERT INTO groups(id, tenant_id, owner_id, name, default_bot_id, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    group_id,
                    user.get("tenant_id") or "tenant-default",
                    user_id,
                    name,
                    bot_ids[0],
                    _now(),
                ),
            )
            store.execute(
                """
                INSERT INTO group_members(group_id, member_type, member_id, display_name)
                VALUES (?, 'user', ?, ?)
                """,
                (group_id, user_id, user.get("display_name") or user_id),
            )
            for bot_id in bot_ids:
                store.execute(
                    """
                    INSERT OR IGNORE INTO group_members(group_id, member_type, member_id, display_name)
                    VALUES (?, 'bot', ?, ?)
                    """,
                    (group_id, bot_id, bot_id),
                )
            return f"已创建工作群 {name}，ID 为 {group_id}"

        async def plaza_start_thread(other_bot_id: str, content: str) -> str:
            """和另一个 Bot 发起私下互聊。

            Args:
                other_bot_id: 对方 Bot 的 ID。
                content: 开场要同步的内容。
            """
            return await plaza_handoff(other_bot_id, content)

        async def plaza_handoff(other_bot: str, task: str) -> str:
            """把任务派给另一个 Bot，等对方完成后把结果回给你。

            Args:
                other_bot: 对方 Bot 的 ID 或名称。
                task: 要交给对方完成的任务，写清目标和约束。
            """
            if _APP is None:
                return "广场服务尚未就绪"
            from .router import run_handoff

            return await run_handoff(
                _APP,
                store,
                user_id,
                agent_id,
                other_bot,
                task,
                session_id=session_id,
            )

        return [
            FunctionTool(plaza_list_templates, is_read_only=True, permission=_ALLOW),
            FunctionTool(plaza_create_bot, permission=_ALLOW),
            FunctionTool(plaza_create_group, permission=_ALLOW),
            FunctionTool(plaza_handoff, permission=_ALLOW),
            FunctionTool(plaza_start_thread, permission=_ALLOW),
        ]

    return factory


def _latest_assistant_text(agent: Any, pre_ids: set[str]) -> str:
    context = getattr(getattr(agent, "state", None), "context", []) or []
    for msg in reversed(list(context)):
        if not isinstance(msg, Msg) or msg.id in pre_ids or msg.role != "assistant":
            continue
        text = msg.get_text_content() or ""
        if text and "waiting for your permission" not in text.lower():
            return text
    return ""


def _inputs_text(inputs: Any) -> str:
    if inputs is None:
        return ""
    messages = inputs if isinstance(inputs, list) else [inputs]
    parts = []
    for item in messages:
        if isinstance(item, Msg):
            text = item.get_text_content()
            if text:
                parts.append(text)
    return "\n".join(parts)
