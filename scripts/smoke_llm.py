"""Real LLM smoke test: 2 live requests, only when env is configured.

Requires ``LLM_API_KEY``, ``LLM_BASE_URL``, and ``LLM_MODEL``.
Without them it prints a clear skip message and exits 0 — it is a
manual smoke check, never part of the offline pytest suite.

With env set, one agent run makes exactly two provider requests:
(a) a simple plan, validated against the strict JSON schema, and
(b) answer synthesis from the tool result. Hard timeout 20s,
max 1 retry, API key never printed.

Usage:
    cp .env.example .env   # fill LLM_* values, never commit .env
    python3 -m scripts.smoke_llm
    # or inline: LLM_API_KEY=... LLM_BASE_URL=... LLM_MODEL=... \
    #     python3 -m scripts.smoke_llm
Exit code: 0 = skipped or passed, 1 = smoke failed.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any

from packages.core import Agent, OpenAICompatibleProvider
from packages.core.safety import redact
from packages.memory import EpisodicMemory
from packages.tools import build_default_registry

REQUIRED_ENV = ("LLM_API_KEY", "LLM_BASE_URL", "LLM_MODEL")
ENV_FILE = Path(__file__).resolve().parent.parent / ".env"


def load_dotenv(env: dict[str, str], path: Path = ENV_FILE) -> dict[str, str]:
    """Fill missing LLM_* values from a local .env file.

    Existing environment wins; values are never printed. Simple
    KEY=VALUE lines only (optional quotes, # comments)."""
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
        if key in REQUIRED_ENV and value and not merged.get(key):
            merged[key] = value
    return merged
SMOKE_TASK = "echo hello from the smoke test"


def main(
    env: dict[str, str] | None = None,
    transport: Any = None,
) -> int:
    env = load_dotenv(dict(os.environ) if env is None else env)
    missing = [name for name in REQUIRED_ENV if not env.get(name)]
    if missing:
        print(
            "smoke_llm: SKIP — missing env: "
            + ", ".join(missing)
            + " (set LLM_API_KEY, LLM_BASE_URL, LLM_MODEL to run the real smoke test)"
        )
        return 0

    provider = OpenAICompatibleProvider(
        base_url=env["LLM_BASE_URL"],
        api_key=env["LLM_API_KEY"],
        model=env["LLM_MODEL"],
        timeout=20.0,
        max_retries=1,
        transport=transport,
    )
    memory = EpisodicMemory(":memory:")
    agent = Agent(
        name="smoke-agent",
        registry=build_default_registry(),
        memory=memory,
        llm_provider=provider,
    )
    try:
        result = agent.run(SMOKE_TASK)
    finally:
        memory.close()

    def clean(text: str) -> str:
        return redact(text).replace(env["LLM_API_KEY"], "[REDACTED]")

    print(f"plan_source   : {result.plan_source}")
    print(f"answer_source : {result.answer_source}")
    print(f"success       : {result.success}")
    print(f"output        : {clean(result.output)[:200]}")
    print(f"answer        : {clean(result.answer)[:200]}")
    passed = (
        result.success
        and result.plan_source == "llm"
        and result.answer_source == "llm"
        and bool(result.answer.strip())
    )
    if not passed:
        plan_detail = next(
            (s.detail for s in result.steps if s.phase == "plan"), ""
        )
        print(f"smoke_llm: FAIL — {clean(plan_detail)[:300]}")
        return 1
    print("smoke_llm: PASS — plan JSON valid, answer synthesized by LLM")
    return 0


if __name__ == "__main__":
    sys.exit(main())
