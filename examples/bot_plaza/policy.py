# -*- coding: utf-8 -*-
"""Subscription-based resource access for published bots."""
from __future__ import annotations

from agentscope.app.access import (
    ResourceAccessPolicyBase,
    ResourceKind,
    ResourcePermission,
    ResourceRef,
)
from agentscope.app.storage import StorageBase

from .store import PlazaStore


class BotSubscriptionPolicy(ResourceAccessPolicyBase):
    """Let a viewer read agents they subscribed to in the plaza."""

    def __init__(self, store: PlazaStore) -> None:
        self._store = store

    async def list_accessible(
        self,
        viewer_id: str,
        kind: ResourceKind,
        storage: StorageBase,
    ) -> list[ResourceRef]:
        del storage
        if kind != ResourceKind.AGENT:
            return []
        rows = self._store.query(
            """
            SELECT listings.owner_id, listings.agent_id
            FROM subscriptions
            JOIN listings ON listings.id = subscriptions.listing_id
            WHERE subscriptions.user_id = ?
              AND listings.status = 'published'
              AND listings.owner_id != ?
            """,
            (viewer_id, viewer_id),
        )
        return [
            ResourceRef(
                kind=ResourceKind.AGENT,
                owner_id=row["owner_id"],
                resource_id=row["agent_id"],
                permission=ResourcePermission.READ,
            )
            for row in rows
        ]
