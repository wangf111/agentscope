# -*- coding: utf-8 -*-
"""Password hashing and token helpers for the bot plaza overlay."""
from __future__ import annotations

import hashlib
import hmac
import secrets


def hash_password(password: str, salt: str | None = None) -> str:
    """Return ``salt$hash`` for a plaintext password."""
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt.encode("utf-8"),
        120_000,
    ).hex()
    return f"{salt}${digest}"


def verify_password(password: str, stored: str) -> bool:
    """Return whether ``password`` matches a stored hash."""
    try:
        salt, digest = stored.split("$", 1)
    except ValueError:
        return False
    candidate = hash_password(password, salt)
    return hmac.compare_digest(candidate, f"{salt}${digest}")


def new_token() -> str:
    """Return a random session token."""
    return secrets.token_urlsafe(32)
