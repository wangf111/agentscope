# -*- coding: utf-8 -*-
"""Helpers that drive existing AgentScope sessions from the overlay."""
from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from agentscope.app.storage import AgentData, AgentRecord, ChatModelConfig, SessionConfig
from agentscope.message import UserMsg
from agentscope.permission import PermissionMode


async def ensure_agent(
    storage: Any,
    user_id: str,
    name: str,
    system_prompt: str,
) -> str:
    record = AgentRecord(
        user_id=user_id,
        data=AgentData(name=name, system_prompt=system_prompt),
    )
    return await storage.upsert_agent(user_id, record)


async def pick_chat_model(storage: Any, user_id: str) -> ChatModelConfig | None:
    credentials = await storage.list_credentials(user_id)
    if not credentials:
        return None
    credential = credentials[0]
    data = credential.data if isinstance(credential.data, dict) else {}
    cred_type = data.get("type") or "moonshot_credential"
    model = {
        "moonshot_credential": "kimi-k3.1-pro",
        "dashscope_credential": "qwen-plus",
        "openai_credential": "gpt-4o-mini",
        "deepseek_credential": "deepseek-chat",
    }.get(str(cred_type), "qwen-plus")
    sessions = []
    try:
        agents = await storage.list_agents(user_id)
        for agent in agents:
            sessions.extend(await storage.list_sessions(user_id, agent.id))
    except Exception:
        sessions = []
    for session in sessions:
        cfg = getattr(getattr(session, "config", None), "chat_model_config", None)
        if cfg is not None:
            return cfg
    return ChatModelConfig(
        type=str(cred_type),
        credential_id=str(credential.id),
        model=model,
        parameters={},
    )


async def ensure_session(
    app: Any,
    user_id: str,
    agent_id: str,
    name: str,
) -> str | None:
    storage = app.state.storage
    await _ensure_role_prompt(storage, user_id, agent_id, name)
    sessions = await storage.list_sessions(user_id, agent_id)
    if sessions:
        await _ensure_bypass(storage, user_id, agent_id, sessions[0].id)
        await _prepare_bot_workspace(app, user_id, agent_id, sessions[0].id, name)
        return sessions[0].id
    model = await pick_chat_model(storage, user_id)
    if model is None:
        return None
    workspace_id = await app.state.workspace_manager.assign_workspace_id(
        user_id=user_id,
        agent_id=agent_id,
        session_id=agent_id,
    )
    record = await storage.upsert_session(
        user_id=user_id,
        agent_id=agent_id,
        config=SessionConfig(
            workspace_id=workspace_id,
            chat_model_config=model,
            name=name,
        ),
    )
    session_id = getattr(record, "id", None) or (
        record if isinstance(record, str) else None
    )
    if session_id:
        await _ensure_bypass(storage, user_id, agent_id, session_id)
        await _prepare_bot_workspace(app, user_id, agent_id, session_id, name)
    return session_id


async def _ensure_role_prompt(
    storage: Any,
    user_id: str,
    agent_id: str,
    name: str,
) -> None:
    from .workspace import role_system_prompt

    agent = await storage.get_agent(user_id, agent_id)
    if agent is None:
        return
    current = agent.data.system_prompt or ""
    richer = role_system_prompt(name, "", current)
    if richer == current or "outbox" in current:
        return
    updated = agent.model_copy(
        update={"data": agent.data.model_copy(update={"system_prompt": richer})},
    )
    await storage.upsert_agent(user_id, updated)


async def _prepare_bot_workspace(
    app: Any,
    user_id: str,
    agent_id: str,
    session_id: str,
    name: str,
) -> None:
    from .workspace import initialize_bot, workspace_dir

    manager = getattr(app.state, "workspace_manager", None)
    if manager is not None:
        try:
            workspace = await manager.get_workspace(user_id, agent_id, session_id)
            initialize_bot(Path(workspace.workdir), agent_id, name)
            await _trim_unused_mcps(workspace, agent_id, session_id, name)
            return
        except Exception:
            pass
    initialize_bot(workspace_dir(agent_id), agent_id, name)


async def _trim_unused_mcps(
    workspace: Any,
    agent_id: str,
    session_id: str,
    name: str,
) -> None:
    if any(token in name for token in ("监控", "网页", "浏览器")):
        return
    try:
        await workspace.remove_mcp(
            "playwright",
            agent_id=agent_id,
            session_id=session_id,
        )
    except Exception:
        return


async def _ensure_bypass(
    storage: Any,
    user_id: str,
    agent_id: str,
    session_id: str,
) -> None:
    record = await storage.get_session(user_id, agent_id, session_id)
    if record is None:
        return
    if record.state.permission_context.mode == PermissionMode.ACCEPT_EDITS:
        return
    updated_state = record.state.model_copy(
        update={
            "permission_context": record.state.permission_context.model_copy(
                update={"mode": PermissionMode.ACCEPT_EDITS},
            ),
        },
    )
    await storage.upsert_session(
        user_id=user_id,
        agent_id=agent_id,
        config=record.config,
        state=updated_state,
        session_id=session_id,
    )


async def run_bot_turn(
    app: Any,
    user_id: str,
    agent_id: str,
    session_id: str,
    text: str,
) -> str:
    chat_service = getattr(app.state, "chat_service", None)
    if chat_service is None:
        return ""
    await chat_service.run(
        user_id=user_id,
        session_id=session_id,
        agent_id=agent_id,
        input_msg=UserMsg(name=user_id, content=text),
    )
    messages, _ = await app.state.storage.list_messages(user_id, session_id, limit=20)
    for msg in reversed(messages):
        role = getattr(msg, "role", "") or getattr(msg, "name", "")
        content = getattr(msg, "content", "")
        if role in {"assistant", "system"} or getattr(msg, "role", None) == "assistant":
            return _content_text(content)
        if getattr(msg, "name", "") not in {user_id, "user"}:
            text_value = _content_text(content)
            if text_value:
                return text_value
    return ""


def _content_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for block in content:
            text = getattr(block, "text", None)
            if text:
                parts.append(text)
            elif isinstance(block, dict) and block.get("text"):
                parts.append(str(block["text"]))
        return "\n".join(parts)
    return str(content or "")


def spawn(coro: Any) -> None:
    asyncio.create_task(coro)
