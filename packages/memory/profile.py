"""Profile memory: structured facts persisted as JSON.

Shape on disk::

    {"facts": {...}, "preferences": {...}, "goals": {...}}

Writes are atomic (temp file + rename) so a crash mid-write cannot
corrupt the profile. String values are secret-redacted before they
are stored. The Phase 1 flat API (``get``/``set``/``update``/
``delete``/``all``) still works: flat keys live in ``facts`` and
``all()`` returns the merged flat view. A Phase 1 flat JSON file is
migrated into ``facts`` on load.
"""
from __future__ import annotations

import copy
import json
import os
import tempfile
from pathlib import Path
from typing import Any

from packages.core.safety import redact

SECTIONS = ("facts", "preferences", "goals")


def _redact_value(value: Any) -> Any:
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, dict):
        return {key: _redact_value(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_redact_value(item) for item in value]
    return value


class ProfileStore:
    def __init__(self, path: str | Path = "profile.json") -> None:
        self.path = Path(path)
        self._data: dict[str, dict[str, Any]] = {section: {} for section in SECTIONS}
        if self.path.exists():
            raw = self.path.read_text(encoding="utf-8").strip()
            if raw:
                loaded = json.loads(raw)
                if not isinstance(loaded, dict):
                    raise ValueError(
                        f"profile file must contain a JSON object: {self.path}"
                    )
                self._data = self._normalize(loaded)

    @staticmethod
    def _normalize(loaded: dict[str, Any]) -> dict[str, dict[str, Any]]:
        data: dict[str, dict[str, Any]] = {section: {} for section in SECTIONS}
        for key, value in loaded.items():
            if key in SECTIONS and isinstance(value, dict):
                data[key].update(value)
            else:  # Phase 1 flat key -> facts
                data["facts"][key] = value
        return data

    # -- structured API ------------------------------------------------
    def remember_fact(
        self, key: str, value: Any, section: str = "facts"
    ) -> None:
        if section not in SECTIONS:
            raise ValueError(
                f"unknown profile section {section!r}; expected one of {SECTIONS}"
            )
        self._data[section][key] = _redact_value(value)
        self._save()

    def get_profile(self) -> dict[str, dict[str, Any]]:
        return copy.deepcopy(self._data)

    def forget_fact(self, key: str, section: str | None = None) -> bool:
        sections = (section,) if section else SECTIONS
        removed = False
        for name in sections:
            if name not in SECTIONS:
                raise ValueError(
                    f"unknown profile section {name!r}; expected one of {SECTIONS}"
                )
            if key in self._data[name]:
                del self._data[name][key]
                removed = True
        if removed:
            self._save()
        return removed

    # -- Phase 1 flat API (kept working) --------------------------------
    def get(self, key: str, default: Any = None) -> Any:
        for section in SECTIONS:
            if key in self._data[section]:
                return self._data[section][key]
        return default

    def set(self, key: str, value: Any) -> None:
        self.remember_fact(key, value, section="facts")

    def update(self, values: dict[str, Any]) -> None:
        for key, value in values.items():
            self._data["facts"][key] = _redact_value(value)
        self._save()

    def delete(self, key: str) -> bool:
        return self.forget_fact(key)

    def all(self) -> dict[str, Any]:
        merged: dict[str, Any] = {}
        for section in SECTIONS:
            merged.update(self._data[section])
        return merged

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(
            dir=str(self.path.parent), prefix=".profile-", suffix=".tmp"
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(self._data, fh, ensure_ascii=False, indent=2, sort_keys=True)
                fh.write("\n")
            os.replace(tmp_name, self.path)
        except BaseException:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise
