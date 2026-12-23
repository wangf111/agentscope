# -*- coding: utf-8 -*-
"""HTTP APIs for the bot plaza overlay."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from agentscope.app.storage import AgentData, AgentRecord

from .runtime import _content_text, ensure_agent, ensure_session, run_bot_turn, spawn
from .store import PlazaStore, _id, _now


def can_delete_bot(user: dict[str, Any], agent_id: str) -> bool:
    return bool(agent_id) and user.get("primary_bot_id") != agent_id


def attach_group_members(
    store: PlazaStore,
    groups: list[dict[str, Any]],
    bots: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    bot_map = {item["agent_id"]: item for item in bots}
    for group in groups:
        rows = store.query(
            """
            SELECT member_id, display_name FROM group_members
            WHERE group_id = ? AND member_type = 'bot'
            ORDER BY rowid
            """,
            (group["id"],),
        )
        group["members"] = [
            {
                "member_type": "bot",
                "member_id": row["member_id"],
                "display_name": (bot_map.get(row["member_id"]) or {}).get("name")
                or row.get("display_name")
                or "",
                "avatar_url": (bot_map.get(row["member_id"]) or {}).get("avatar_url") or "",
            }
            for row in rows
        ]
    return groups


class AuthBody(BaseModel):
    username: str
    password: str
    display_name: str = ""


class ListingBody(BaseModel):
    agent_id: str
    name: str = ""
    summary: str = ""
    category: str = "通用"
    avatar_url: str = ""


class ReviewBody(BaseModel):
    decision: str
    reason: str = ""


class RatingBody(BaseModel):
    score: int = Field(ge=1, le=5)
    comment: str = ""


class ProfileBody(BaseModel):
    name: str | None = None
    avatar_url: str | None = None
    summary: str | None = None
    rules: str | None = None
    example_task: str | None = None


class FolderBody(BaseModel):
    name: str = "新建分组"


class FolderItemBody(BaseModel):
    item_type: str
    item_id: str


class FolderMoveBody(BaseModel):
    item_type: str
    item_id: str
    folder_id: str | None = None


class FolderReorderBody(BaseModel):
    direction: str


class SidebarBody(BaseModel):
    item_type: str
    item_id: str
    pinned: bool | None = None
    hidden: bool | None = None


class GroupRenameBody(BaseModel):
    name: str


class GroupBody(BaseModel):
    name: str
    member_user_ids: list[str] = []
    member_bot_ids: list[str] = []
    default_bot_id: str = ""


class GroupMemberBody(BaseModel):
    member_bot_ids: list[str] = []


class MessageBody(BaseModel):
    content: str
    mention_bot_ids: list[str] = []


class ThreadBody(BaseModel):
    bot_a: str
    bot_b: str
    content: str = ""


class PreferenceBody(BaseModel):
    content: str


class CreateBotBody(BaseModel):
    template_id: str
    name: str = ""


class PrimaryBody(BaseModel):
    agent_id: str


def build_router(store: PlazaStore) -> APIRouter:
    router = APIRouter(prefix="/bot-plaza", tags=["bot-plaza"])

    def current_user(request: Request) -> dict[str, Any]:
        token = ""
        authorization = request.headers.get("authorization") or ""
        if authorization.lower().startswith("bearer "):
            token = authorization[7:].strip()
        if token:
            user = store.user_by_token(token)
            if user:
                return user
        user_id = request.headers.get("x-user-id")
        if user_id:
            user = store.get_user(user_id)
            if user:
                return user
            return {
                "id": user_id,
                "tenant_id": "tenant-default",
                "username": user_id,
                "display_name": user_id,
                "roles": ["user"],
                "avatar_url": "",
                "primary_bot_id": "",
            }
        raise HTTPException(status_code=401, detail="未登录")

    def require_role(user: dict[str, Any], *roles: str) -> None:
        if not set(user.get("roles") or []).intersection(roles):
            raise HTTPException(status_code=403, detail="没有权限")

    @router.post("/auth/register")
    async def register(body: AuthBody) -> dict[str, Any]:
        if store.get_user_by_username(body.username):
            raise HTTPException(status_code=409, detail="用户名已存在")
        store.create_user(body.username, body.password, body.display_name or body.username)
        user = store.authenticate(body.username, body.password)
        return user or {}

    @router.post("/auth/login")
    async def login(body: AuthBody) -> dict[str, Any]:
        user = store.authenticate(body.username, body.password)
        if not user:
            raise HTTPException(status_code=401, detail="用户名或密码错误")
        return user

    @router.get("/me")
    async def me(request: Request) -> dict[str, Any]:
        user = current_user(request)
        await _ensure_primary_bot(request, user)
        fresh = store.get_user(user["id"]) or user
        return fresh

    @router.get("/home")
    async def home(request: Request) -> dict[str, Any]:
        user = current_user(request)
        await _restore_profile_agents(request, user)
        await _ensure_primary_bot(request, user)
        user = store.get_user(user["id"]) or user
        storage = request.app.state.storage
        bots = []
        for agent in await storage.list_agents(user["id"]):
            if getattr(agent, "source", "user") != "user":
                continue
            bots.append(await _bot_card(storage, user["id"], agent.id, agent.data.name))
        for row in store.query(
            """
            SELECT listings.* FROM subscriptions
            JOIN listings ON listings.id = subscriptions.listing_id
            WHERE subscriptions.user_id = ? AND listings.status = 'published'
            """,
            (user["id"],),
        ):
            if row["agent_id"] not in {item["agent_id"] for item in bots}:
                bots.append(
                    await _bot_card(
                        storage,
                        row["owner_id"],
                        row["agent_id"],
                        row["name"],
                        row,
                        session_user_id=user["id"],
                    )
                )
        groups = store.query(
            """
            SELECT groups.* FROM groups
            JOIN group_members ON group_members.group_id = groups.id
            WHERE group_members.member_type = 'user' AND group_members.member_id = ?
            ORDER BY groups.created_at DESC
            """,
            (user["id"],),
        )
        store.dedupe_user_library(user["id"])
        groups = store.query(
            """
            SELECT groups.* FROM groups
            JOIN group_members ON group_members.group_id = groups.id
            WHERE group_members.member_type = 'user' AND group_members.member_id = ?
            ORDER BY groups.created_at DESC
            """,
            (user["id"],),
        )
        folders = store.query(
            "SELECT * FROM folders WHERE user_id = ? ORDER BY sort_order, created_at",
            (user["id"],),
        )
        for folder in folders:
            folder["items"] = store.query(
                "SELECT item_type, item_id FROM folder_items WHERE folder_id = ?",
                (folder["id"],),
            )
        seen_groups: set[str] = set()
        unique_groups = []
        for group in groups:
            key = f"{group.get('owner_id')}:{group.get('name')}"
            if key in seen_groups:
                continue
            seen_groups.add(key)
            unique_groups.append(group)
        groups = attach_group_members(store, unique_groups, bots)
        return {
            "user": user,
            "primary_bot_id": user.get("primary_bot_id") or "",
            "bots": bots,
            "groups": groups,
            "folders": folders,
            "threads": store.query(
                "SELECT * FROM threads WHERE user_id = ? ORDER BY created_at DESC",
                (user["id"],),
            ),
            "inbox": store.query(
                "SELECT * FROM inbox WHERE user_id = ? ORDER BY updated_at DESC",
                (user["id"],),
            ),
            "sidebar": store.list_sidebar(user["id"]),
        }

    @router.post("/inbox/{kind}/{ref_id}/read")
    async def mark_inbox_read(kind: str, ref_id: str, request: Request) -> dict[str, Any]:
        user = current_user(request)
        store.execute(
            "UPDATE inbox SET unread = 0 WHERE user_id = ? AND kind = ? AND ref_id = ?",
            (user["id"], kind, ref_id),
        )
        return {"ok": True}

    @router.post("/inbox/{kind}/{ref_id}/unread")
    async def mark_inbox_unread(kind: str, ref_id: str, request: Request) -> dict[str, Any]:
        user = current_user(request)
        current = store.query_one(
            "SELECT * FROM inbox WHERE user_id = ? AND kind = ? AND ref_id = ?",
            (user["id"], kind, ref_id),
        )
        if current:
            store.execute(
                "UPDATE inbox SET unread = 1, updated_at = ? WHERE id = ?",
                (_now(), current["id"]),
            )
        else:
            store.execute(
                """
                INSERT INTO inbox(id, user_id, kind, ref_id, title, preview, unread, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, 1, ?)
                """,
                (_id(), user["id"], kind, ref_id, kind, "标为未读", _now()),
            )
        return {"ok": True}

    @router.post("/sidebar")
    async def update_sidebar(body: SidebarBody, request: Request) -> dict[str, Any]:
        user = current_user(request)
        return store.upsert_sidebar(
            user["id"],
            body.item_type,
            body.item_id,
            pinned=None if body.pinned is None else int(body.pinned),
            hidden=None if body.hidden is None else int(body.hidden),
        )

    @router.get("/listings")
    async def list_listings(
        request: Request,
        q: str = "",
        category: str = "",
    ) -> dict[str, Any]:
        user = current_user(request)
        sql = "SELECT * FROM listings WHERE tenant_id = ? AND status = 'published'"
        args: list[Any] = [user["tenant_id"]]
        if category:
            sql += " AND category = ?"
            args.append(category)
        if q:
            sql += " AND (name LIKE ? OR summary LIKE ?)"
            args.extend([f"%{q}%", f"%{q}%"])
        sql += " ORDER BY subscribe_count DESC, updated_at DESC"
        items = store.query(sql, tuple(args))
        subscribed = {
            row["listing_id"]
            for row in store.query(
                "SELECT listing_id FROM subscriptions WHERE user_id = ?",
                (user["id"],),
            )
        }
        for item in items:
            item["subscribed"] = item["id"] in subscribed
        return {"items": items}

    @router.post("/listings")
    async def create_listing(body: ListingBody, request: Request) -> dict[str, Any]:
        user = current_user(request)
        require_role(user, "publisher", "admin", "owner")
        agent = await request.app.state.storage.get_agent(user["id"], body.agent_id)
        if agent is None:
            raise HTTPException(status_code=404, detail="智能体不存在")
        existing = store.query_one(
            """
            SELECT * FROM listings
            WHERE owner_id = ? AND agent_id = ? AND status IN ('pending', 'published')
            ORDER BY updated_at DESC
            """,
            (user["id"], body.agent_id),
        )
        if existing:
            return existing
        listing_id = _id()
        now = _now()
        store.execute(
            """
            INSERT INTO listings(
                id, tenant_id, publisher_id, agent_id, owner_id, name, avatar_url,
                summary, category, status, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?)
            """,
            (
                listing_id,
                user["tenant_id"],
                user["id"],
                body.agent_id,
                user["id"],
                body.name or agent.data.name,
                body.avatar_url,
                body.summary,
                body.category,
                now,
                now,
            ),
        )
        return store.query_one("SELECT * FROM listings WHERE id = ?", (listing_id,)) or {}

    @router.get("/reviews")
    async def pending_reviews(request: Request) -> dict[str, Any]:
        user = current_user(request)
        require_role(user, "reviewer", "admin", "owner")
        return {
            "items": store.query(
                "SELECT * FROM listings WHERE tenant_id = ? AND status = 'pending'",
                (user["tenant_id"],),
            )
        }

    @router.post("/listings/{listing_id}/review")
    async def review_listing(
        listing_id: str,
        body: ReviewBody,
        request: Request,
    ) -> dict[str, Any]:
        user = current_user(request)
        require_role(user, "reviewer", "admin", "owner")
        listing = store.query_one("SELECT * FROM listings WHERE id = ?", (listing_id,))
        if not listing:
            raise HTTPException(status_code=404, detail="上架申请不存在")
        status = "published" if body.decision == "approve" else "rejected"
        store.execute(
            "UPDATE listings SET status = ?, updated_at = ? WHERE id = ?",
            (status, _now(), listing_id),
        )
        store.execute(
            """
            INSERT INTO reviews(id, listing_id, reviewer_id, decision, reason, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (_id(), listing_id, user["id"], body.decision, body.reason, _now()),
        )
        return store.query_one("SELECT * FROM listings WHERE id = ?", (listing_id,)) or {}

    @router.post("/listings/{listing_id}/subscribe")
    async def subscribe(listing_id: str, request: Request) -> dict[str, Any]:
        user = current_user(request)
        listing = store.query_one(
            "SELECT * FROM listings WHERE id = ? AND status = 'published'",
            (listing_id,),
        )
        if not listing:
            raise HTTPException(status_code=404, detail="Bot 未上架")
        store.execute(
            """
            INSERT OR IGNORE INTO subscriptions(user_id, listing_id, created_at)
            VALUES (?, ?, ?)
            """,
            (user["id"], listing_id, _now()),
        )
        store.execute(
            "UPDATE listings SET subscribe_count = (SELECT COUNT(*) FROM subscriptions WHERE listing_id = ?) WHERE id = ?",
            (listing_id, listing_id),
        )
        return {"ok": True}

    @router.post("/listings/{listing_id}/unsubscribe")
    async def unsubscribe(listing_id: str, request: Request) -> dict[str, Any]:
        user = current_user(request)
        store.execute(
            "DELETE FROM subscriptions WHERE user_id = ? AND listing_id = ?",
            (user["id"], listing_id),
        )
        store.execute(
            "UPDATE listings SET subscribe_count = (SELECT COUNT(*) FROM subscriptions WHERE listing_id = ?) WHERE id = ?",
            (listing_id, listing_id),
        )
        return {"ok": True}

    @router.post("/listings/{listing_id}/rating")
    async def rate(listing_id: str, body: RatingBody, request: Request) -> dict[str, Any]:
        user = current_user(request)
        store.execute(
            """
            INSERT INTO ratings(user_id, listing_id, score, comment, created_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(user_id, listing_id) DO UPDATE SET
                score = excluded.score,
                comment = excluded.comment,
                created_at = excluded.created_at
            """,
            (user["id"], listing_id, body.score, body.comment, _now()),
        )
        stats = store.query_one(
            "SELECT AVG(score) AS avg, COUNT(*) AS cnt FROM ratings WHERE listing_id = ?",
            (listing_id,),
        ) or {"avg": 0, "cnt": 0}
        store.execute(
            "UPDATE listings SET rating_avg = ?, rating_count = ? WHERE id = ?",
            (float(stats["avg"] or 0), int(stats["cnt"] or 0), listing_id),
        )
        return {"ok": True, "rating_avg": stats["avg"], "rating_count": stats["cnt"]}

    @router.get("/bots/{agent_id}")
    async def bot_detail(agent_id: str, request: Request) -> dict[str, Any]:
        user = current_user(request)
        await _restore_profile_agents(request, user)
        storage = request.app.state.storage
        agent = await storage.get_agent(user["id"], agent_id)
        owner_id = user["id"]
        if agent is None:
            listing = store.query_one(
                """
                SELECT listings.* FROM listings
                JOIN subscriptions ON subscriptions.listing_id = listings.id
                WHERE subscriptions.user_id = ? AND listings.agent_id = ?
                """,
                (user["id"], agent_id),
            )
            if not listing:
                raise HTTPException(status_code=404, detail="Bot 不可见")
            owner_id = listing["owner_id"]
            agent = await storage.get_agent(owner_id, agent_id)
        if agent is None:
            raise HTTPException(status_code=404, detail="Bot 不存在")
        profile = store.get_profile(agent_id)
        pref = store.query_one(
            "SELECT content FROM preferences WHERE user_id = ? AND agent_id = ?",
            (user["id"], agent_id),
        )
        session_id = await ensure_session(request.app, user["id"], agent_id, agent.data.name)
        return {
            "agent_id": agent_id,
            "owner_id": owner_id,
            "name": agent.data.name,
            "system_prompt": agent.data.system_prompt,
            "session_id": session_id,
            "profile": profile,
            "preference": (pref or {}).get("content") or "",
            "memory": _read_bot_memory(agent_id),
            "handoffs": store.query(
                """
                SELECT * FROM handoffs
                WHERE user_id = ? AND (from_bot_id = ? OR to_bot_id = ?)
                ORDER BY created_at
                """,
                (user["id"], agent_id, agent_id),
            ),
            "artifacts": _bot_artifacts(agent_id, agent.data.name, profile.get("summary") or ""),
            "skills": _bot_skills(agent_id, agent.data.name, profile.get("summary") or ""),
        }

    @router.patch("/bots/{agent_id}")
    async def update_bot(agent_id: str, body: ProfileBody, request: Request) -> dict[str, Any]:
        user = current_user(request)
        agent = await request.app.state.storage.get_agent(user["id"], agent_id)
        if agent is None:
            raise HTTPException(status_code=403, detail="只能修改自己的 Bot")
        name = agent.data.name
        if body.name is not None:
            name = body.name.strip()
            if not name:
                raise HTTPException(status_code=400, detail="Bot 名称不能为空")
            updated = agent.model_copy(
                update={"data": agent.data.model_copy(update={"name": name})},
            )
            await request.app.state.storage.upsert_agent(user["id"], updated)
            store.execute(
                "UPDATE listings SET name = ?, updated_at = ? WHERE agent_id = ? AND owner_id = ?",
                (name, _now(), agent_id, user["id"]),
            )
            store.execute(
                "UPDATE inbox SET title = ? WHERE user_id = ? AND kind = 'bot' AND ref_id = ?",
                (name, user["id"], agent_id),
            )
        profile = store.upsert_profile(
            agent_id,
            user["id"],
            avatar_url=body.avatar_url,
            summary=body.summary,
            rules=body.rules,
            example_task=body.example_task,
        )
        return {**profile, "name": name, "agent_id": agent_id}

    @router.post("/bots/{agent_id}/inbox")
    async def touch_bot_inbox(agent_id: str, request: Request) -> dict[str, Any]:
        user = current_user(request)
        detail = await bot_detail(agent_id, request)
        preview = ""
        session_id = detail.get("session_id") or ""
        if session_id:
            messages, _ = await request.app.state.storage.list_messages(
                user["id"],
                session_id,
                limit=20,
            )
            if messages:
                latest = max(
                    messages,
                    key=lambda item: str(getattr(item, "created_at", "") or ""),
                )
                preview = _content_text(getattr(latest, "content", ""))[:80]
        _touch_inbox(
            store,
            user["id"],
            "bot",
            agent_id,
            detail.get("name") or "Bot",
            preview or "有新消息",
            unread=0,
        )
        return {"ok": True}

    @router.post("/bots/{agent_id}/session")
    async def open_session(agent_id: str, request: Request) -> dict[str, Any]:
        user = current_user(request)
        detail = await bot_detail(agent_id, request)
        if not detail.get("session_id"):
            raise HTTPException(status_code=400, detail="请先配置可用的模型凭证")
        return detail

    @router.post("/primary")
    async def set_primary(body: PrimaryBody, request: Request) -> dict[str, Any]:
        user = current_user(request)
        store.set_primary_bot(user["id"], body.agent_id)
        return store.get_user(user["id"]) or {}

    @router.get("/templates")
    async def templates(request: Request) -> dict[str, Any]:
        current_user(request)
        return {"items": store.query("SELECT * FROM templates")}

    @router.post("/bots")
    async def create_bot(body: CreateBotBody, request: Request) -> dict[str, Any]:
        user = current_user(request)
        template = store.query_one("SELECT * FROM templates WHERE id = ?", (body.template_id,))
        if not template:
            raise HTTPException(status_code=404, detail="模板不存在")
        name = body.name or template["name"]
        from .workspace import role_system_prompt

        agent_id = await ensure_agent(
            request.app.state.storage,
            user["id"],
            name,
            role_system_prompt(name, template.get("summary") or "", template["system_prompt"]),
        )
        store.upsert_profile(
            agent_id,
            user["id"],
            summary=template["summary"],
            avatar_url=template.get("avatar_url") or "",
        )
        session_id = await ensure_session(request.app, user["id"], agent_id, name)
        return {"agent_id": agent_id, "session_id": session_id, "name": name}

    @router.delete("/bots/{agent_id}")
    async def delete_bot(agent_id: str, request: Request) -> dict[str, Any]:
        user = current_user(request)
        agent = await request.app.state.storage.get_agent(user["id"], agent_id)
        if agent is None:
            raise HTTPException(status_code=403, detail="只能删除自己的 Bot")
        if not can_delete_bot(user, agent_id):
            raise HTTPException(status_code=400, detail="主 Bot 不能删除")
        await request.app.state.storage.delete_agent(user["id"], agent_id)
        store.purge_bot(user["id"], agent_id)
        return {"ok": True}

    @router.post("/folders")
    async def create_folder(body: FolderBody, request: Request) -> dict[str, Any]:
        user = current_user(request)
        name = store.unique_folder_name(user["id"], (body.name or "新建分组").strip() or "新建分组")
        folder_id = _id()
        store.execute(
            "INSERT INTO folders(id, user_id, name, sort_order, created_at) VALUES (?, ?, ?, ?, ?)",
            (folder_id, user["id"], name, store.next_folder_sort(user["id"]), _now()),
        )
        folder = store.query_one("SELECT * FROM folders WHERE id = ?", (folder_id,)) or {}
        folder["items"] = []
        return folder

    @router.patch("/folders/{folder_id}")
    async def rename_folder(folder_id: str, body: FolderBody, request: Request) -> dict[str, Any]:
        user = current_user(request)
        folder = store.query_one(
            "SELECT * FROM folders WHERE id = ? AND user_id = ?",
            (folder_id, user["id"]),
        )
        if not folder:
            raise HTTPException(status_code=404, detail="分组不存在")
        name = (body.name or "").strip()
        if not name:
            raise HTTPException(status_code=400, detail="分组名称不能为空")
        store.execute(
            "UPDATE folders SET name = ? WHERE id = ? AND user_id = ?",
            (name, folder_id, user["id"]),
        )
        return store.query_one("SELECT * FROM folders WHERE id = ?", (folder_id,)) or {}

    @router.post("/folders/{folder_id}/reorder")
    async def reorder_folder(
        folder_id: str,
        body: FolderReorderBody,
        request: Request,
    ) -> dict[str, Any]:
        user = current_user(request)
        folder = store.query_one(
            "SELECT * FROM folders WHERE id = ? AND user_id = ?",
            (folder_id, user["id"]),
        )
        if not folder:
            raise HTTPException(status_code=404, detail="分组不存在")
        if body.direction not in {"up", "down"}:
            raise HTTPException(status_code=400, detail="只能上移或下移")
        store.reorder_folder(user["id"], folder_id, body.direction)
        return {"ok": True}

    @router.delete("/folders/{folder_id}")
    async def delete_folder(folder_id: str, request: Request) -> dict[str, Any]:
        user = current_user(request)
        folder = store.query_one(
            "SELECT * FROM folders WHERE id = ? AND user_id = ?",
            (folder_id, user["id"]),
        )
        if not folder:
            raise HTTPException(status_code=404, detail="分组不存在")
        store.execute("DELETE FROM folder_items WHERE folder_id = ?", (folder_id,))
        store.execute("DELETE FROM folders WHERE id = ? AND user_id = ?", (folder_id, user["id"]))
        return {"ok": True}

    @router.post("/folders/move")
    async def move_folder_item(body: FolderMoveBody, request: Request) -> dict[str, Any]:
        user = current_user(request)
        if body.folder_id:
            folder = store.query_one(
                "SELECT * FROM folders WHERE id = ? AND user_id = ?",
                (body.folder_id, user["id"]),
            )
            if not folder:
                raise HTTPException(status_code=404, detail="分组不存在")
        store.move_folder_item(user["id"], body.item_type, body.item_id, body.folder_id)
        return {"ok": True}

    @router.post("/folders/{folder_id}/items")
    async def add_folder_item(
        folder_id: str,
        body: FolderItemBody,
        request: Request,
    ) -> dict[str, Any]:
        user = current_user(request)
        folder = store.query_one(
            "SELECT * FROM folders WHERE id = ? AND user_id = ?",
            (folder_id, user["id"]),
        )
        if not folder:
            raise HTTPException(status_code=404, detail="分组不存在")
        store.move_folder_item(user["id"], body.item_type, body.item_id, folder_id)
        return {"ok": True}

    @router.post("/groups")
    async def create_group(body: GroupBody, request: Request) -> dict[str, Any]:
        user = current_user(request)
        existing = store.query_one(
            "SELECT * FROM groups WHERE owner_id = ? AND name = ? ORDER BY created_at DESC",
            (user["id"], body.name),
        )
        if existing:
            return await group_detail(existing["id"], request)
        group_id = _id()
        default_bot = body.default_bot_id or (body.member_bot_ids[0] if body.member_bot_ids else "")
        store.execute(
            """
            INSERT INTO groups(id, tenant_id, owner_id, name, default_bot_id, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (group_id, user["tenant_id"], user["id"], body.name, default_bot, _now()),
        )
        store.execute(
            """
            INSERT INTO group_members(group_id, member_type, member_id, display_name)
            VALUES (?, 'user', ?, ?)
            """,
            (group_id, user["id"], user["display_name"]),
        )
        for uid in body.member_user_ids:
            member = store.get_user(uid)
            store.execute(
                """
                INSERT OR IGNORE INTO group_members(group_id, member_type, member_id, display_name)
                VALUES (?, 'user', ?, ?)
                """,
                (group_id, uid, (member or {}).get("display_name") or uid),
            )
        for bot_id in body.member_bot_ids:
            bot_name = await _agent_name(request.app.state.storage, user["id"], bot_id)
            store.execute(
                """
                INSERT OR IGNORE INTO group_members(group_id, member_type, member_id, display_name)
                VALUES (?, 'bot', ?, ?)
                """,
                (group_id, bot_id, bot_name),
            )
        return await group_detail(group_id, request)

    @router.patch("/groups/{group_id}")
    async def rename_group(group_id: str, body: GroupRenameBody, request: Request) -> dict[str, Any]:
        user = current_user(request)
        _require_group_member(store, group_id, user["id"])
        group = store.query_one("SELECT * FROM groups WHERE id = ?", (group_id,))
        if not group or group.get("owner_id") != user["id"]:
            raise HTTPException(status_code=403, detail="只能重命名自己创建的群聊")
        name = body.name.strip()
        if not name:
            raise HTTPException(status_code=400, detail="群名称不能为空")
        store.execute("UPDATE groups SET name = ? WHERE id = ?", (name, group_id))
        return await group_detail(group_id, request)

    @router.delete("/groups/{group_id}")
    async def delete_group(group_id: str, request: Request) -> dict[str, Any]:
        user = current_user(request)
        group = store.query_one("SELECT * FROM groups WHERE id = ?", (group_id,))
        if not group:
            raise HTTPException(status_code=404, detail="群聊不存在")
        if group.get("owner_id") != user["id"]:
            store.execute(
                "DELETE FROM group_members WHERE group_id = ? AND member_type = 'user' AND member_id = ?",
                (group_id, user["id"]),
            )
            return {"ok": True}
        store.execute("DELETE FROM group_messages WHERE group_id = ?", (group_id,))
        store.execute("DELETE FROM group_members WHERE group_id = ?", (group_id,))
        store.execute(
            "DELETE FROM folder_items WHERE item_type = 'group' AND item_id = ?",
            (group_id,),
        )
        store.execute("DELETE FROM inbox WHERE kind = 'group' AND ref_id = ?", (group_id,))
        store.execute("DELETE FROM groups WHERE id = ?", (group_id,))
        return {"ok": True}

    @router.post("/groups/{group_id}/members")
    async def add_group_members(
        group_id: str,
        body: GroupMemberBody,
        request: Request,
    ) -> dict[str, Any]:
        user = current_user(request)
        _require_group_member(store, group_id, user["id"])
        for bot_id in body.member_bot_ids:
            bot_name = await _agent_name(request.app.state.storage, user["id"], bot_id)
            store.execute(
                """
                INSERT OR IGNORE INTO group_members(group_id, member_type, member_id, display_name)
                VALUES (?, 'bot', ?, ?)
                """,
                (group_id, bot_id, bot_name),
            )
        return await group_detail(group_id, request)

    @router.get("/groups/{group_id}")
    async def group_detail(group_id: str, request: Request) -> dict[str, Any]:
        user = current_user(request)
        _require_group_member(store, group_id, user["id"])
        group = store.query_one("SELECT * FROM groups WHERE id = ?", (group_id,))
        members = store.query("SELECT * FROM group_members WHERE group_id = ?", (group_id,))
        messages = store.query(
            "SELECT * FROM group_messages WHERE group_id = ? ORDER BY created_at",
            (group_id,),
        )
        storage = request.app.state.storage
        for member in members:
            if member.get("member_type") == "bot":
                member["display_name"] = await _agent_name(
                    storage,
                    user["id"],
                    member["member_id"],
                    member.get("display_name") or "",
                )
        for message in messages:
            if message.get("sender_type") == "bot":
                message["sender_name"] = await _agent_name(
                    storage,
                    user["id"],
                    message["sender_id"],
                    message.get("sender_name") or "",
                )
        return {"group": group, "members": members, "messages": messages}

    @router.post("/groups/{group_id}/messages")
    async def post_group_message(
        group_id: str,
        body: MessageBody,
        request: Request,
    ) -> dict[str, Any]:
        user = current_user(request)
        _require_group_member(store, group_id, user["id"])
        store.execute(
            """
            INSERT INTO group_messages(
                id, group_id, sender_type, sender_id, sender_name, content, created_at
            ) VALUES (?, ?, 'user', ?, ?, ?, ?)
            """,
            (_id(), group_id, user["id"], user["display_name"], body.content, _now()),
        )
        group = store.query_one("SELECT * FROM groups WHERE id = ?", (group_id,)) or {}
        bot_ids = await _resolve_group_targets(
            request.app,
            store,
            user,
            group_id,
            body.content,
            body.mention_bot_ids,
        )
        spawn(_reply_group(request.app, store, user, group_id, body.content, bot_ids))
        _touch_inbox(
            store,
            user["id"],
            "group",
            group_id,
            group.get("name") or "工作群",
            body.content,
            unread=0,
        )
        return await group_detail(group_id, request)

    @router.post("/threads")
    async def create_thread(body: ThreadBody, request: Request) -> dict[str, Any]:
        user = current_user(request)
        thread_id = _id()
        store.execute(
            """
            INSERT INTO threads(id, user_id, bot_a, bot_b, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (thread_id, user["id"], body.bot_a, body.bot_b, _now()),
        )
        if body.content:
            spawn(_run_thread(request.app, store, user, thread_id, body.content))
        _touch_inbox(store, user["id"], "thread", thread_id, "Bot 互聊", body.content or "互聊已开始")
        return await thread_detail(thread_id, request)

    @router.get("/threads/{thread_id}")
    async def thread_detail(thread_id: str, request: Request) -> dict[str, Any]:
        user = current_user(request)
        thread = store.query_one(
            "SELECT * FROM threads WHERE id = ? AND user_id = ?",
            (thread_id, user["id"]),
        )
        if not thread:
            raise HTTPException(status_code=404, detail="互聊记录不存在")
        messages = store.query(
            "SELECT * FROM thread_messages WHERE thread_id = ? ORDER BY created_at",
            (thread_id,),
        )
        return {"thread": thread, "messages": messages}

    @router.delete("/threads/{thread_id}")
    async def delete_thread(thread_id: str, request: Request) -> dict[str, Any]:
        user = current_user(request)
        if not store.delete_thread(user["id"], thread_id):
            raise HTTPException(status_code=404, detail="互聊记录不存在")
        return {"ok": True}

    @router.post("/bots/{agent_id}/files")
    async def upload_bot_file(
        agent_id: str,
        request: Request,
        file: UploadFile = File(...),
    ) -> dict[str, Any]:
        user = current_user(request)
        await bot_detail(agent_id, request)
        from .workspace import save_upload, workspace_dir

        data = await file.read()
        if not data:
            raise HTTPException(status_code=400, detail="文件是空的")
        try:
            saved = save_upload(workspace_dir(agent_id), file.filename or "upload.bin", data)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return saved

    @router.get("/bots/{agent_id}/artifacts")
    async def list_bot_artifacts(agent_id: str, request: Request) -> dict[str, Any]:
        user = current_user(request)
        detail = await bot_detail(agent_id, request)
        return {"items": detail.get("artifacts") or []}

    @router.get("/bots/{agent_id}/artifacts/content")
    async def read_bot_artifact(
        agent_id: str,
        path: str,
        request: Request,
    ) -> Any:
        current_user(request)
        await bot_detail(agent_id, request)
        from .workspace import safe_artifact_path, workspace_dir

        try:
            target = safe_artifact_path(workspace_dir(agent_id), path)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if not target.exists() or not target.is_file():
            raise HTTPException(status_code=404, detail="产物不存在")
        suffix = target.suffix.lower()
        media = "text/plain; charset=utf-8" if suffix in {".md", ".txt", ".csv", ".json", ".log"} else None
        return FileResponse(target, media_type=media, filename=target.name)

    @router.post("/bots/{agent_id}/preference")
    async def save_preference(
        agent_id: str,
        body: PreferenceBody,
        request: Request,
    ) -> dict[str, Any]:
        user = current_user(request)
        current = store.query_one(
            "SELECT content FROM preferences WHERE user_id = ? AND agent_id = ?",
            (user["id"], agent_id),
        )
        merged = body.content
        if current and current.get("content") and body.content not in current["content"]:
            merged = current["content"].rstrip() + "\n" + body.content
        store.execute(
            """
            INSERT INTO preferences(user_id, agent_id, content, updated_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(user_id, agent_id) DO UPDATE SET
                content = excluded.content,
                updated_at = excluded.updated_at
            """,
            (user["id"], agent_id, merged, _now()),
        )
        return {"content": merged}

    return router


async def _bot_card(
    storage: Any,
    owner_id: str,
    agent_id: str,
    name: str,
    listing: dict[str, Any] | None = None,
    session_user_id: str | None = None,
) -> dict[str, Any]:
    from .attach import get_store

    store = get_store()
    profile = store.get_profile(agent_id)
    sessions = await storage.list_sessions(session_user_id or owner_id, agent_id)
    preview = ""
    session_id = sessions[0].id if sessions else ""
    if sessions:
        messages, _ = await storage.list_messages(owner_id, sessions[0].id, limit=1)
        if messages:
            preview = _content_text(getattr(messages[-1], "content", ""))[:80]
    return {
        "agent_id": agent_id,
        "owner_id": owner_id,
        "name": listing["name"] if listing else name,
        "avatar_url": (listing or {}).get("avatar_url") or profile.get("avatar_url") or "",
        "summary": (listing or {}).get("summary") or profile.get("summary") or "",
        "preview": preview,
        "session_id": session_id,
        "listing_id": (listing or {}).get("id") or "",
        "subscribed": bool(listing),
    }


async def _restore_profile_agents(request: Request, user: dict[str, Any]) -> None:
    from .attach import get_store

    storage = request.app.state.storage
    store = get_store()
    listings = {
        row["agent_id"]: row
        for row in store.query(
            "SELECT agent_id, name, summary FROM listings WHERE owner_id = ?",
            (user["id"],),
        )
    }
    restore_ids = {
        profile["agent_id"]
        for profile in store.query(
            "SELECT agent_id FROM profiles WHERE owner_id = ?",
            (user["id"],),
        )
    }
    restore_ids.update(listings)
    profiles = {
        row["agent_id"]: row
        for row in store.query(
            "SELECT agent_id, summary FROM profiles WHERE owner_id = ?",
            (user["id"],),
        )
    }
    for agent_id in restore_ids:
        if await storage.get_agent(user["id"], agent_id):
            continue
        listing = listings.get(agent_id) or {}
        profile = profiles.get(agent_id) or {}
        name = listing.get("name") or profile.get("summary") or "Bot"
        prompt = listing.get("summary") or profile.get("summary") or f"你是{name}。"
        await storage.upsert_agent(
            user["id"],
            AgentRecord(
                id=agent_id,
                user_id=user["id"],
                data=AgentData(id=agent_id, name=name, system_prompt=prompt),
            ),
        )
        if agent_id not in profiles:
            store.upsert_profile(
                agent_id,
                user["id"],
                summary=listing.get("summary") or profile.get("summary") or "",
            )


async def _ensure_primary_bot(request: Request, user: dict[str, Any]) -> None:
    if user.get("primary_bot_id") and await request.app.state.storage.get_agent(
        user["id"],
        user["primary_bot_id"],
    ):
        return
    if user.get("primary_bot_id"):
        user = {**user, "primary_bot_id": ""}
    storage = request.app.state.storage
    agents = [
        agent
        for agent in await storage.list_agents(user["id"])
        if getattr(agent, "source", "user") == "user"
    ]
    if agents:
        store_id = agents[0].id
    else:
        store_id = await ensure_agent(
            storage,
            user["id"],
            "集团秘书长",
            "你是用户的主 Bot，负责理解目标、协调其他助手，并先给出结论。",
        )
        from .attach import get_store

        get_store().upsert_profile(store_id, user["id"], summary="默认主 Bot")
    from .attach import get_store

    get_store().set_primary_bot(user["id"], store_id)


def _bot_artifacts(agent_id: str, name: str, summary: str) -> list[dict[str, Any]]:
    from .workspace import initialize_bot, list_artifacts, workspace_dir

    root = workspace_dir(agent_id)
    initialize_bot(root, agent_id, name, summary)
    return list_artifacts(root)


def _bot_skills(agent_id: str, name: str, summary: str) -> list[str]:
    from .workspace import initialize_bot, workspace_dir

    return initialize_bot(workspace_dir(agent_id), agent_id, name, summary)["skills"]


def _read_bot_memory(agent_id: str) -> dict[str, Any]:
    memory_dir = (
        Path(__file__).resolve().parents[1]
        / "agent_service"
        / "workspaces"
        / agent_id
        / "Memory"
    )
    index_path = memory_dir / "MEMORY.md"
    files = []
    if memory_dir.exists():
        for path in sorted(memory_dir.glob("*.md")):
            files.append(
                {
                    "name": path.name,
                    "content": path.read_text(encoding="utf-8")[:4000],
                }
            )
    return {
        "enabled": True,
        "index": index_path.read_text(encoding="utf-8")[:4000] if index_path.exists() else "",
        "files": files,
    }


def _touch_inbox(
    store: PlazaStore,
    user_id: str,
    kind: str,
    ref_id: str,
    title: str,
    preview: str,
    unread: int = 1,
) -> None:
    current = store.query_one(
        "SELECT id FROM inbox WHERE user_id = ? AND kind = ? AND ref_id = ?",
        (user_id, kind, ref_id),
    )
    if current:
        store.execute(
            """
            UPDATE inbox
            SET title = ?, preview = ?, unread = ?, updated_at = ?
            WHERE id = ?
            """,
            (title, preview[:80], unread, _now(), current["id"]),
        )
        return
    store.execute(
        """
        INSERT INTO inbox(id, user_id, kind, ref_id, title, preview, unread, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (_id(), user_id, kind, ref_id, title, preview[:80], unread, _now()),
    )


async def _agent_name(
    storage: Any,
    user_id: str,
    agent_id: str,
    fallback: str = "",
) -> str:
    try:
        agent = await storage.get_agent(user_id, agent_id)
    except Exception:
        agent = None
    if agent is not None:
        return getattr(getattr(agent, "data", None), "name", "") or fallback or agent_id
    return fallback or agent_id


def _require_group_member(store: PlazaStore, group_id: str, user_id: str) -> None:
    row = store.query_one(
        """
        SELECT 1 FROM group_members
        WHERE group_id = ? AND member_type = 'user' AND member_id = ?
        """,
        (group_id, user_id),
    )
    if not row:
        raise HTTPException(status_code=403, detail="不在该群中")


async def _resolve_group_targets(
    app: Any,
    store: PlazaStore,
    user: dict[str, Any],
    group_id: str,
    content: str,
    mention_bot_ids: list[str],
) -> list[str]:
    members = store.query(
        "SELECT * FROM group_members WHERE group_id = ? AND member_type = 'bot'",
        (group_id,),
    )
    named: list[tuple[str, str]] = []
    for member in members:
        name = await _agent_name(
            app.state.storage,
            user["id"],
            member["member_id"],
            member.get("display_name") or "",
        )
        named.append((member["member_id"], name))
    if "@所有人" in content or "@everyone" in content.lower():
        return [item[0] for item in named]
    mentioned = [
        bot_id
        for bot_id, name in named
        if name and f"@{name}" in content
    ]
    if mention_bot_ids:
        allowed = {item[0] for item in named}
        picked = [bot_id for bot_id in mention_bot_ids if bot_id in allowed]
        if picked:
            return picked
    if mentioned:
        return mentioned
    group = store.query_one("SELECT * FROM groups WHERE id = ?", (group_id,)) or {}
    default_bot = group.get("default_bot_id") or (named[0][0] if named else "")
    return [default_bot] if default_bot else []


async def _group_prompt(
    app: Any,
    store: PlazaStore,
    user: dict[str, Any],
    group_id: str,
    content: str,
) -> tuple[str, str, str]:
    group = store.query_one("SELECT * FROM groups WHERE id = ?", (group_id,)) or {}
    members = store.query(
        "SELECT * FROM group_members WHERE group_id = ? AND member_type = 'bot'",
        (group_id,),
    )
    names = []
    for member in members:
        names.append(
            await _agent_name(
                app.state.storage,
                user["id"],
                member["member_id"],
                member.get("display_name") or "",
            )
        )
    history = store.query(
        """
        SELECT sender_name, content FROM group_messages
        WHERE group_id = ? ORDER BY created_at DESC LIMIT 12
        """,
        (group_id,),
    )
    lines = [f"{row['sender_name']}: {row['content']}" for row in reversed(history)]
    prompt = (
        f"你正在工作群「{group.get('name') or '工作群'}」。\n"
        f"成员：{'、'.join(names) or '无'}\n"
        "最近消息：\n"
        + ("\n".join(lines) if lines else "（暂无）")
        + f"\n\n请回复这条消息：\n{content}"
    )
    return prompt, group.get("name") or "工作群", "、".join(names)


async def _reply_group(
    app: Any,
    store: PlazaStore,
    user: dict[str, Any],
    group_id: str,
    content: str,
    bot_ids: list[str],
) -> None:
    from .agent_ext import clear_turn_context, set_turn_context

    prompt, group_name, member_names = await _group_prompt(app, store, user, group_id, content)
    for bot_id in bot_ids:
        if not bot_id:
            continue
        session_id = await ensure_session(app, user["id"], bot_id, bot_id)
        if not session_id:
            reply = "当前账号还没有可用模型，暂时无法让 Bot 回复。"
        else:
            set_turn_context(
                bot_id,
                group_id=group_id,
                group_name=group_name,
                member_names=member_names,
                session_id=session_id,
                handoff_depth=0,
            )
            try:
                reply = await run_bot_turn(app, user["id"], bot_id, session_id, prompt)
            except Exception as exc:  # noqa: BLE001
                reply = f"Bot 回复失败：{exc}"
            finally:
                clear_turn_context(bot_id)
        bot_name = await _agent_name(app.state.storage, user["id"], bot_id)
        store.execute(
            """
            INSERT INTO group_messages(
                id, group_id, sender_type, sender_id, sender_name, content, created_at
            ) VALUES (?, ?, 'bot', ?, ?, ?, ?)
            """,
            (_id(), group_id, bot_id, bot_name, reply or "（无回复）", _now()),
        )
        group = store.query_one("SELECT * FROM groups WHERE id = ?", (group_id,)) or {}
        _touch_inbox(
            store,
            user["id"],
            "group",
            group_id,
            group.get("name") or "工作群",
            f"{bot_name}: {reply or '（无回复）'}",
        )


async def run_handoff(
    app: Any,
    store: PlazaStore,
    user_id: str,
    from_bot_id: str,
    other_bot: str,
    task: str,
    session_id: str = "",
) -> str:
    from .agent_ext import clear_turn_context, get_turn_context, set_turn_context

    task = (task or "").strip()
    if not task:
        return "任务内容不能为空"
    context = get_turn_context(from_bot_id)
    depth = int(context.get("handoff_depth") or 0)
    if depth >= 2:
        return "当前交接层数已满，请直接给出你能完成的部分。"
    to_bot_id = await _resolve_bot_ref(app, store, user_id, other_bot, context.get("group_id") or "")
    if not to_bot_id:
        return f"找不到 Bot：{other_bot}"
    if to_bot_id == from_bot_id:
        return "不能把任务派给自己"
    from_name = await _agent_name(app.state.storage, user_id, from_bot_id)
    to_name = await _agent_name(app.state.storage, user_id, to_bot_id)
    handoff_id = _id()
    now = _now()
    group_id = str(context.get("group_id") or "")
    store.execute(
        """
        INSERT INTO handoffs(
            id, user_id, from_bot_id, to_bot_id, group_id, task, reply, status, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, '', 'running', ?, ?)
        """,
        (handoff_id, user_id, from_bot_id, to_bot_id, group_id, task, now, now),
    )
    if group_id:
        store.execute(
            """
            INSERT INTO group_messages(
                id, group_id, sender_type, sender_id, sender_name, content, created_at
            ) VALUES (?, ?, 'bot', ?, ?, ?, ?)
            """,
            (_id(), group_id, from_bot_id, from_name, f"已派活给 {to_name}：{task}", _now()),
        )
    to_session = await ensure_session(app, user_id, to_bot_id, to_name)
    reply = ""
    if not to_session:
        reply = "对方还没有可用模型，暂时无法接手。"
    else:
        set_turn_context(
            to_bot_id,
            group_id=group_id,
            group_name=context.get("group_name") or "",
            member_names=context.get("member_names") or "",
            session_id=to_session,
            handoff_depth=depth + 1,
        )
        try:
            reply = await run_bot_turn(
                app,
                user_id,
                to_bot_id,
                to_session,
                f"来自 {from_name} 的任务：\n{task}\n\n请完成后直接给出结果，我会把结果回传给派活的 Bot。",
            )
        except Exception as exc:  # noqa: BLE001
            reply = f"对方处理失败：{exc}"
        finally:
            clear_turn_context(to_bot_id)
    store.execute(
        "UPDATE handoffs SET reply = ?, status = ?, updated_at = ? WHERE id = ?",
        (reply or "（无回复）", "done", _now(), handoff_id),
    )
    if group_id:
        store.execute(
            """
            INSERT INTO group_messages(
                id, group_id, sender_type, sender_id, sender_name, content, created_at
            ) VALUES (?, ?, 'bot', ?, ?, ?, ?)
            """,
            (_id(), group_id, to_bot_id, to_name, reply or "（无回复）", _now()),
        )
    return f"{to_name} 已完成任务并回复：\n{reply or '（无回复）'}"


async def _resolve_bot_ref(
    app: Any,
    store: PlazaStore,
    user_id: str,
    other_bot: str,
    group_id: str = "",
) -> str:
    target = (other_bot or "").strip()
    if not target:
        return ""
    agent = await app.state.storage.get_agent(user_id, target)
    if agent is not None:
        return target
    agents = await app.state.storage.list_agents(user_id)
    for item in agents:
        if getattr(getattr(item, "data", None), "name", "") == target:
            return item.id
    if group_id:
        members = store.query(
            "SELECT * FROM group_members WHERE group_id = ? AND member_type = 'bot'",
            (group_id,),
        )
        for member in members:
            name = await _agent_name(app.state.storage, user_id, member["member_id"], member.get("display_name") or "")
            if name == target or member["member_id"] == target:
                return member["member_id"]
    return ""


async def _run_thread(
    app: Any,
    store: PlazaStore,
    user: dict[str, Any],
    thread_id: str,
    content: str,
) -> None:
    thread = store.query_one("SELECT * FROM threads WHERE id = ?", (thread_id,))
    if not thread:
        return
    first = thread["bot_a"]
    second = thread["bot_b"]
    session_a = await ensure_session(app, user["id"], first, first)
    reply_a = ""
    if session_a:
        reply_a = await run_bot_turn(app, user["id"], first, session_a, content)
    store.execute(
        """
        INSERT INTO thread_messages(id, thread_id, sender_bot_id, content, created_at)
        VALUES (?, ?, ?, ?, ?)
        """,
        (_id(), thread_id, first, reply_a or "当前账号还没有可用模型，暂时无法互聊。", _now()),
    )
    session_b = await ensure_session(app, user["id"], second, second)
    reply_b = ""
    if session_b:
        reply_b = await run_bot_turn(
            app,
            user["id"],
            second,
            session_b,
            reply_a or content,
        )
    store.execute(
        """
        INSERT INTO thread_messages(id, thread_id, sender_bot_id, content, created_at)
        VALUES (?, ?, ?, ?, ?)
        """,
        (_id(), thread_id, second, reply_b or "（无回复）", _now()),
    )
    _touch_inbox(
        store,
        user["id"],
        "thread",
        thread_id,
        "Bot 互聊",
        reply_b or reply_a or content,
    )
