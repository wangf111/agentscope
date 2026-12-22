# -*- coding: utf-8 -*-
"""Content-Security-Policy helpers for MCP App documents."""
from __future__ import annotations

from typing import Iterable, Mapping, Sequence


def _join(values: Iterable[str]) -> str:
    """Join CSP source tokens, dropping blanks."""
    return " ".join(item for item in values if item)


def build_csp_header(
    csp: Mapping[str, object] | None,
    *,
    frame_ancestors: Sequence[str],
) -> str:
    """Build a CSP header for a host-served MCP App document.

    Args:
        csp (`Mapping[str, object] | None`):
            The resource ``_meta.ui.csp`` object.
        frame_ancestors (`Sequence[str]`):
            Origins allowed to embed the App iframe.

    Returns:
        `str`:
            The ``Content-Security-Policy`` header value.
    """
    data = csp or {}
    resource_domains = [
        str(item) for item in (data.get("resourceDomains") or []) if item
    ]
    connect_domains = [
        str(item) for item in (data.get("connectDomains") or []) if item
    ]
    frame_domains = [
        str(item) for item in (data.get("frameDomains") or []) if item
    ]
    base_uri_domains = [
        str(item) for item in (data.get("baseUriDomains") or []) if item
    ]
    ancestors = list(frame_ancestors) or ["'none'"]
    return "; ".join(
        [
            "default-src 'none'",
            _join(
                [
                    "script-src 'self' 'unsafe-inline' 'unsafe-eval'",
                    *resource_domains,
                ],
            ),
            _join(
                ["style-src 'self' 'unsafe-inline'", *resource_domains],
            ),
            _join(["img-src 'self' data:", *resource_domains]),
            _join(["font-src 'self'", *resource_domains]),
            _join(["media-src 'self' data:", *resource_domains]),
            _join(["connect-src 'self'", *connect_domains]),
            (
                _join(["frame-src", *frame_domains])
                if frame_domains
                else "frame-src 'none'"
            ),
            "object-src 'none'",
            (
                _join(["base-uri", *base_uri_domains])
                if base_uri_domains
                else "base-uri 'self'"
            ),
            _join(["frame-ancestors", *ancestors]),
        ],
    )
