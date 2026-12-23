# -*- coding: utf-8 -*-
"""Attach plaza routes and seed local overlay data."""
from __future__ import annotations

import os
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware import Middleware

from .agent_ext import bind_plaza_app, build_bot_middleware_factory, build_bot_tool_factory
from .http_middleware import BotAuthMiddleware
from .router import build_router
from .store import PlazaStore

_STORE: PlazaStore | None = None


def get_store() -> PlazaStore:
    global _STORE
    if _STORE is None:
        root = Path(__file__).resolve().parent
        db_path = os.getenv("BOT_PLAZA_DB", str(root / "data" / "plaza.sqlite"))
        _STORE = PlazaStore(db_path)
        _STORE.seed_if_empty()
    return _STORE


def attach_bot_plaza(app: FastAPI) -> FastAPI:
    store = get_store()
    app.state.bot_plaza_store = store
    bind_plaza_app(app)
    app.include_router(build_router(store))
    return app


def plaza_auth_middleware(store: PlazaStore | None = None) -> Middleware:
    return Middleware(BotAuthMiddleware, store=store or get_store())
