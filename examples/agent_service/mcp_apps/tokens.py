# -*- coding: utf-8 -*-
"""Short-lived HMAC tokens for MCP App iframe document loads."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from dataclasses import dataclass

DEFAULT_VIEW_TOKEN_TTL = 120


@dataclass(frozen=True)
class McpAppViewClaims:
    """Claims bound to one MCP App view load."""

    user_id: str
    agent_id: str
    session_id: str
    mcp_name: str
    resource_uri: str


def _b64encode(raw: bytes) -> str:
    """Encode bytes as URL-safe base64 without padding."""
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _b64decode(raw: str) -> bytes:
    """Decode URL-safe base64 that may omit padding."""
    padding = "=" * (-len(raw) % 4)
    return base64.urlsafe_b64decode(raw + padding)


def sign_view_token(
    secret: str,
    claims: McpAppViewClaims,
    ttl: int = DEFAULT_VIEW_TOKEN_TTL,
) -> tuple[str, int]:
    """Mint a view token.

    Args:
        secret (`str`):
            HMAC secret.
        claims (`McpAppViewClaims`):
            The bound view claims.
        ttl (`int`, optional):
            Lifetime in seconds.

    Returns:
        `tuple[str, int]`:
            The token and its expiry unix timestamp.
    """
    expires_at = int(time.time()) + ttl
    payload = {
        "u": claims.user_id,
        "a": claims.agent_id,
        "s": claims.session_id,
        "m": claims.mcp_name,
        "r": claims.resource_uri,
        "e": expires_at,
    }
    body = _b64encode(
        json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode(
            "utf-8",
        ),
    )
    signature = _b64encode(
        hmac.new(
            secret.encode("utf-8"),
            body.encode("ascii"),
            hashlib.sha256,
        ).digest(),
    )
    return f"{body}.{signature}", expires_at


def verify_view_token(secret: str, token: str) -> McpAppViewClaims:
    """Verify a view token and return its claims.

    Args:
        secret (`str`):
            HMAC secret.
        token (`str`):
            The token from the iframe URL.

    Returns:
        `McpAppViewClaims`:
            The verified claims.

    Raises:
        `ValueError`:
            If the token is malformed, expired, or tampered with.
    """
    try:
        body, signature = token.split(".", 1)
    except ValueError as exc:
        raise ValueError("Malformed MCP App view token.") from exc
    expected = _b64encode(
        hmac.new(
            secret.encode("utf-8"),
            body.encode("ascii"),
            hashlib.sha256,
        ).digest(),
    )
    if not hmac.compare_digest(signature, expected):
        raise ValueError("Invalid MCP App view token.")
    try:
        payload = json.loads(_b64decode(body).decode("utf-8"))
    except (ValueError, json.JSONDecodeError) as exc:
        raise ValueError("Malformed MCP App view token.") from exc
    expires_at = int(payload.get("e") or 0)
    if expires_at < int(time.time()):
        raise ValueError("MCP App view token has expired.")
    try:
        return McpAppViewClaims(
            user_id=str(payload["u"]),
            agent_id=str(payload["a"]),
            session_id=str(payload["s"]),
            mcp_name=str(payload["m"]),
            resource_uri=str(payload["r"]),
        )
    except KeyError as exc:
        raise ValueError("Malformed MCP App view token.") from exc
