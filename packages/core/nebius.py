"""Nebius Token Factory provider — direct API, no third-party router.

Official docs (docs.tokenfactory.nebius.com, checked 29 Dec 2026):
OpenAI-compatible API at ``https://api.tokenfactory.nebius.com/v1/``,
auth ``Authorization: Bearer $NEBIUS_API_KEY``, chat completions at
``/v1/chat/completions``, model IDs carry the publisher prefix
(e.g. ``moonshotai/Kimi-K2.5``, ``meta-llama/Meta-Llama-3.1-70B-Instruct``).

This adapter calls Token Factory directly — a hard requirement for
hosted inference in the Nebius AI Builder Hackathon. The key comes
from the ``NEBIUS_API_KEY`` environment variable only; it is never
hardcoded, logged, or included in errors (inherited behavior).
"""
from __future__ import annotations

import os
from typing import Any

from packages.core.llm import OpenAICompatibleProvider

NEBIUS_BASE_URL = "https://api.tokenfactory.nebius.com/v1"
# Default from official docs examples; override with NEBIUS_MODEL
# after checking the live catalog for the account's region.
DEFAULT_NEBIUS_MODEL = "moonshotai/Kimi-K2.5"


class NebiusTokenFactoryProvider(OpenAICompatibleProvider):
    """Token Factory chat completions via the direct endpoint."""

    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        timeout: float | None = None,
        max_retries: int | None = None,
        transport: Any = None,
    ) -> None:
        super().__init__(
            base_url=NEBIUS_BASE_URL,
            api_key=api_key if api_key is not None else os.environ.get("NEBIUS_API_KEY", ""),
            model=model or os.environ.get("NEBIUS_MODEL") or DEFAULT_NEBIUS_MODEL,
            timeout=timeout,
            max_retries=max_retries,
            transport=transport,
        )


def nebius_provider_from_env() -> NebiusTokenFactoryProvider | None:
    """Provider when ``NEBIUS_API_KEY`` is set, else ``None``.

    ``None`` keeps the agent on its deterministic fallback — no
    crash, no network, no silent router substitution.
    """
    if not os.environ.get("NEBIUS_API_KEY"):
        return None
    return NebiusTokenFactoryProvider()
