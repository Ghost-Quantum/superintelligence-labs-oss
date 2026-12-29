"""Nebius Token Factory smoke: direct API, only with a real key.

Without ``NEBIUS_API_KEY`` prints SKIP and exits 0. With it, one
agent run makes two direct Token Factory requests (plan +
synthesis) and reports plan_source/answer_source. The key is read
from the environment (or local .env), never printed.

    cp .env.example .env   # set NEBIUS_API_KEY, optional NEBIUS_MODEL
    python3 -m scripts.smoke_nebius
"""
from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any

from packages.core import Agent
from packages.core.nebius import NebiusTokenFactoryProvider
from packages.core.safety import redact
from packages.memory import EpisodicMemory
from packages.tools import build_default_registry

ENV_FILE = Path(__file__).resolve().parent.parent / ".env"
KEYS = ("NEBIUS_API_KEY", "NEBIUS_MODEL")


def load_dotenv(env: dict[str, str], path: Path = ENV_FILE) -> dict[str, str]:
    merged = dict(env)
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return merged
    for line in lines:
        text = line.strip()
        if not text or text.startswith("#") or "=" not in text:
            continue
        key, _, value = text.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key in KEYS and value and not merged.get(key):
            merged[key] = value
    return merged


def main(env: dict[str, str] | None = None, transport: Any = None) -> int:
    env = load_dotenv(dict(os.environ) if env is None else env)
    if not env.get("NEBIUS_API_KEY"):
        print("smoke_nebius: SKIP — NEBIUS_API_KEY not set "
              "(Builder Program key pending; no live call made)")
        return 0
    provider = NebiusTokenFactoryProvider(
        api_key=env["NEBIUS_API_KEY"],
        model=env.get("NEBIUS_MODEL") or None,
        timeout=20.0,
        max_retries=1,
        transport=transport,
    )
    memory = EpisodicMemory(":memory:")
    agent = Agent(
        name="nebius-smoke",
        registry=build_default_registry(),
        memory=memory,
        llm_provider=provider,
    )
    try:
        result = agent.run("echo hello from Token Factory")
    finally:
        memory.close()

    def clean(text: str) -> str:
        return redact(text).replace(env["NEBIUS_API_KEY"], "[REDACTED]")

    print(f"endpoint      : {provider.base_url}/chat/completions (direct)")
    print(f"model         : {provider.model}")
    print(f"plan_source   : {result.plan_source}")
    print(f"answer_source : {result.answer_source}")
    print(f"answer        : {clean(result.answer)[:200]}")
    passed = (
        result.success
        and result.plan_source == "llm"
        and result.answer_source == "llm"
    )
    print("smoke_nebius:", "PASS" if passed else "FAIL")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
