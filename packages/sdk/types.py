"""SDK result types: plain dataclasses with ``to_dict()``."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class RunResult:
    task: str
    output: str
    answer: str
    plan_source: str  # llm | rule | rule-fallback
    answer_source: str  # llm | fallback
    success: bool

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class MemoryHit:
    task: str
    result: str
    score: float = 0.0
    agent: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class Profile:
    facts: dict[str, Any] = field(default_factory=dict)
    preferences: dict[str, Any] = field(default_factory=dict)
    goals: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Profile":
        return cls(
            facts=dict(data.get("facts") or {}),
            preferences=dict(data.get("preferences") or {}),
            goals=dict(data.get("goals") or {}),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "facts": dict(self.facts),
            "preferences": dict(self.preferences),
            "goals": dict(self.goals),
        }
