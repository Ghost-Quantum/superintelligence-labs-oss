"""Safety policy and secret redaction.

Stdlib only. Secrets are never logged: anything that looks like a
credential is replaced with ``[REDACTED]`` before it reaches a log,
a step record, or persistent memory.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

_SECRET_PATTERNS = [
    # PEM private-key blocks, whole block first
    re.compile(
        r"-----BEGIN [^-]*PRIVATE KEY-----.*?-----END [^-]*PRIVATE KEY-----",
        re.DOTALL,
    ),
    re.compile(r"(?i)\bPRIVATE KEY\b"),
    # key=value / key: value style credentials
    re.compile(
        r"(?i)\b(api[_-]?key|access[_-]?token|auth[_-]?token|token|password|passwd|"
        r"secret|private[_-]?key)\b\s*[:=]\s*\S+"
    ),
    # Bearer tokens
    re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._\-]+"),
    # Common provider key shapes (sk-..., ghp_..., AKIA...)
    re.compile(r"\bsk-[A-Za-z0-9_\-]{8,}\b"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{8,}\b"),
    re.compile(r"\bAKIA[A-Z0-9]{16}\b"),
]


def redact(text: object) -> str:
    """Return ``text`` as a string with credential-looking values removed."""
    out = str(text)
    for pattern in _SECRET_PATTERNS:
        out = pattern.sub("[REDACTED]", out)
    return out


class SafetyError(ValueError):
    """Raised when a task or tool call violates the safety policy."""


@dataclass
class SafetyPolicy:
    """Bounds for one agent run.

    ``allowed_tools=None`` means every registered tool is allowed.
    Pass a set to restrict the agent to exactly those tools.
    """

    max_steps: int = 8
    max_task_chars: int = 4000
    allowed_tools: set[str] | None = None
    blocked_terms: tuple[str, ...] = field(default_factory=tuple)

    def check_task(self, task: str) -> str:
        task = (task or "").strip()
        if not task:
            raise SafetyError("task must not be empty")
        if len(task) > self.max_task_chars:
            raise SafetyError(
                f"task too long: {len(task)} > {self.max_task_chars} chars"
            )
        lowered = task.lower()
        for term in self.blocked_terms:
            if term.lower() in lowered:
                raise SafetyError(f"task contains blocked term: {term!r}")
        return task

    def check_tool(self, tool_name: str) -> None:
        if self.allowed_tools is not None and tool_name not in self.allowed_tools:
            raise SafetyError(f"tool not allowed by policy: {tool_name!r}")

    def check_step_budget(self, step_index: int) -> None:
        if step_index >= self.max_steps:
            raise SafetyError(f"step budget exceeded: max {self.max_steps} steps")
