"""Planning: turn a task string into an ordered list of steps.

Two planners, same output type:
- ``RuleBasedPlanner``: deterministic, offline, always available.
- ``plan_with_llm``: asks an LLM provider for a JSON plan, validates
  it strictly, and falls back to the rule-based planner on any
  failure (no provider, provider error, invalid JSON/schema).
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Literal

from packages.core.llm import PLAN_JSON_SCHEMA, validate_plan
from packages.core.safety import redact


@dataclass
class PlanStep:
    kind: Literal["tool", "answer"]
    description: str
    tool_name: str | None = None
    tool_args: dict[str, Any] = field(default_factory=dict)
    reason: str = ""


@dataclass
class Plan:
    task: str
    steps: list[PlanStep] = field(default_factory=list)
    source: str = "rule"  # rule | llm | rule-fallback
    fallback_reason: str = ""

    def __len__(self) -> int:
        return len(self.steps)


class RuleBasedPlanner:
    """Deterministic planner.

    Rules:
    - ``echo <text>`` / ``echo: <text>`` -> one ``echo`` tool step.
    - anything else -> one direct-answer step.
    """

    def plan(self, task: str, context: str = "") -> Plan:
        task = task.strip()
        lowered = task.lower()
        for prefix in ("echo:", "echo "):
            if lowered.startswith(prefix):
                text = task[len(prefix):].strip()
                return Plan(
                    task=task,
                    steps=[
                        PlanStep(
                            kind="tool",
                            description=f"Echo the requested text: {text!r}",
                            tool_name="echo",
                            tool_args={"text": text},
                            reason="rule: echo prefix",
                        )
                    ],
                )
        return Plan(
            task=task,
            steps=[
                PlanStep(
                    kind="answer",
                    description=f"Answer directly: {task}",
                    reason="rule: direct answer",
                )
            ],
        )


def _known_tools(tools_schema: Any) -> list[str]:
    names: list[str] = []
    for item in tools_schema or []:
        if isinstance(item, str):
            names.append(item)
        elif isinstance(item, dict) and isinstance(item.get("name"), str):
            names.append(item["name"])
    return names


def plan_with_llm(
    task: str,
    context: str = "",
    tools_schema: Any = None,
    provider: Any = None,
) -> Plan:
    """LLM plan with automatic rule-based fallback. Never raises
    for provider/validation problems; the returned plan's ``source``
    says which path produced it."""
    fallback = RuleBasedPlanner().plan(task, context=context)
    if provider is None:
        fallback.source = "rule-fallback"
        fallback.fallback_reason = "no LLM provider configured"
        return fallback
    known = _known_tools(tools_schema)
    messages = [
        {
            "role": "system",
            "content": (
                "You are a planner. Reply with JSON only, matching this schema: "
                + json.dumps(PLAN_JSON_SCHEMA)
                + " Use at most 5 steps. Use only these tools: "
                + (", ".join(known) if known else "(none)")
                + ". Set tool to null for a direct-answer step."
            ),
        },
        {
            "role": "user",
            # Redacted: secrets in the task/context never leave the
            # process, even to the configured LLM provider.
            "content": (
                f"Task: {redact(task)}\n"
                f"Context:\n{redact(context) if context else '(none)'}\n"
                f"Tools: {json.dumps(tools_schema or [])}"
            ),
        },
    ]
    try:
        raw = provider.complete(messages, json_schema=PLAN_JSON_SCHEMA)
        validated = validate_plan(raw, known_tools=known)
    except Exception as exc:
        fallback.source = "rule-fallback"
        fallback.fallback_reason = redact(str(exc)) or exc.__class__.__name__
        return fallback
    steps = [
        PlanStep(
            kind="tool" if step["tool"] else "answer",
            description=step["action"],
            tool_name=step["tool"],
            tool_args=dict(step["args"]),
            reason=step["reason"],
        )
        for step in validated["steps"]
    ]
    return Plan(task=task.strip(), steps=steps, source="llm")
