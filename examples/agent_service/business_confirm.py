# -*- coding: utf-8 -*-
"""Ask the user for business confirmation instead of tool permission."""
from __future__ import annotations

from typing import Any, Awaitable, Callable

from agentscope.middleware import MiddlewareBase
from agentscope.workspace import WorkspaceBase

MiddlewareFactory = Callable[..., Awaitable[list[MiddlewareBase]]]

BUSINESS_CONFIRM_PROMPT = """
## Business confirmation
Tool permission is already granted for this session. Do not wait for a
tool approval card. Ask the user only when a business decision is needed.

- Use AskUser for choices, missing business facts, and irreversible
  actions such as save, submit, delete, or approve.
- If a tool declaration includes ``requires_confirmation=true``, or the
  description says the action needs user confirmation, call AskUser
  first and continue only after the user agrees.
- Read-only lookups, identity checks, catalog search, and schema lookup
  do not need confirmation.
- Opening an interactive form is not itself a write. Show the form and
  wait for the user to complete it.
- Never submit, save, delete, or approve a business record unless the
  user has confirmed that specific action.
""".strip()


class BusinessConfirmMiddleware(MiddlewareBase):
    """Tell the agent to confirm business actions with AskUser."""

    async def on_system_prompt(
        self,
        agent: Any,
        current_prompt: str,
    ) -> str:
        """Append business-confirmation instructions to the system prompt.

        Args:
            agent (`Any`):
                The running agent. Unused.
            current_prompt (`str`):
                The prompt assembled so far.

        Returns:
            `str`:
                The prompt with confirmation instructions appended once.
        """
        del agent
        if BUSINESS_CONFIRM_PROMPT in current_prompt:
            return current_prompt
        return f"{current_prompt.rstrip()}\n\n{BUSINESS_CONFIRM_PROMPT}"


def build_business_confirm_middleware_factory(
    inner: MiddlewareFactory | None = None,
) -> MiddlewareFactory:
    """Wrap an existing middleware factory with business confirmation.

    Args:
        inner (`MiddlewareFactory | None`, optional):
            The original ``extra_agent_middlewares`` factory.

    Returns:
        `MiddlewareFactory`:
            A factory that keeps existing middleware and appends the
            confirmation adapter.
    """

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
        middlewares.append(BusinessConfirmMiddleware())
        return middlewares

    return factory
