"""Build a compact, redacted, deterministic context string.

Sections, in order: structured profile (facts, preferences, goals),
top-k semantic recall, and a one-line summary of the last episode.
"""
from __future__ import annotations

from typing import Any

from packages.core.safety import redact


def _profile_lines(profile: Any) -> list[str]:
    if hasattr(profile, "get_profile"):
        structured = profile.get_profile()
        lines: list[str] = []
        for section in ("facts", "preferences", "goals"):
            values = structured.get(section) or {}
            for key in sorted(values):
                lines.append(f"- {key}: {values[key]}")
        return lines
    facts = profile.all()
    return [f"- {key}: {facts[key]}" for key in sorted(facts)]


def _episode_line(hit: Any) -> str:
    if isinstance(hit, dict):
        return f"- {hit.get('task', '')} -> {hit.get('result', '')}"
    return f"- {hit}"


def build_context(
    task: str,
    episodic: Any | None = None,
    profile: Any | None = None,
    limit: int = 3,
    max_chars: int = 2000,
) -> str:
    """Combine profile + semantic recall + last episode into one string.

    ``episodic`` needs ``semantic_recall`` or ``recall`` (and ideally
    ``recent``); ``profile`` needs ``get_profile()`` or ``all()``.
    Both are optional.
    """
    sections: list[str] = []

    if profile is not None:
        lines = _profile_lines(profile)
        if lines:
            sections.append("Profile:\n" + "\n".join(lines))

    if episodic is not None:
        if hasattr(episodic, "semantic_recall"):
            hits = episodic.semantic_recall(task, top_k=limit)
        else:
            hits = episodic.recall(task, limit=limit)
        if hits:
            sections.append(
                "Relevant past episodes:\n"
                + "\n".join(_episode_line(hit) for hit in hits)
            )
        if hasattr(episodic, "recent"):
            last = episodic.recent(limit=1)
            if last:
                sections.append(
                    "Last episode:\n" + _episode_line(last[0])
                )

    context = redact("\n\n".join(sections))
    if len(context) > max_chars:
        context = context[: max_chars - 1].rstrip() + "…"
    return context
