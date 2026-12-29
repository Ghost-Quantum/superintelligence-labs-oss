"""Episodic memory: append-only episode log in SQLite (stdlib).

Phase 2 adds a lightweight local embedding: each episode stores a
bag-of-words term-frequency vector (JSON) over its task+result, and
``semantic_recall`` ranks episodes by pure-Python cosine similarity.
No network, no vector DB. Set ``MEMORY_EMBEDDING=off`` (or pass
``embedding=False``) to disable vectors; recall then falls back to
keyword matching. This is lexical similarity, not a neural embedding
— the ``semantic_recall`` interface is the seam for a real one later.
"""
from __future__ import annotations

import json
import math
import os
import re
import sqlite3
import time
from collections import Counter
from pathlib import Path
from typing import Any

from packages.core.safety import redact

_SCHEMA = """
CREATE TABLE IF NOT EXISTS episodes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL,
    agent TEXT NOT NULL,
    task TEXT NOT NULL,
    observation TEXT NOT NULL DEFAULT '',
    action TEXT NOT NULL DEFAULT '',
    result TEXT NOT NULL DEFAULT '',
    embedding TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_episodes_ts ON episodes(ts);
"""

_STOPWORDS = frozenset(
    "the a an and or of to in on for with is are was were be been it this that "
    "i you he she we they my your our me him her us them do does did done "
    "yang dan di ke dari untuk dengan adalah ini itu saya kamu dia kami "
    "tidak ada akan sudah juga atau pada dalam".split()
)
_TOKEN_RE = re.compile(r"[a-z0-9]+")


def _stem(token: str) -> str:
    """Very light suffix stripping so echo/echoed/echoing match."""
    for suffix in ("ing", "edly", "ed", "es", "s"):
        if token.endswith(suffix) and len(token) - len(suffix) >= 3:
            return token[: -len(suffix)]
    return token


def tokenize(text: str) -> list[str]:
    return [
        _stem(tok)
        for tok in _TOKEN_RE.findall(text.lower())
        if len(tok) >= 3 and tok not in _STOPWORDS
    ]


def embed(text: str) -> dict[str, float]:
    """Bag-of-words term-frequency vector (L2-normalized)."""
    tokens = tokenize(text)
    if not tokens:
        return {}
    counts = Counter(tokens)
    norm = math.sqrt(sum(c * c for c in counts.values()))
    return {tok: count / norm for tok, count in counts.items()}


def cosine(a: dict[str, float], b: dict[str, float]) -> float:
    if not a or not b:
        return 0.0
    if len(a) > len(b):
        a, b = b, a
    return sum(weight * b.get(tok, 0.0) for tok, weight in a.items())


class EpisodicMemory:
    """SQLite-backed episodic log. ``path=':memory:'`` for tests."""

    def __init__(
        self, path: str | Path = "memory.db", embedding: bool | None = None
    ) -> None:
        self.path = str(path)
        if embedding is None:
            embedding = os.environ.get("MEMORY_EMBEDDING", "local").lower() != "off"
        self.embedding_enabled = embedding
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self.path)
        self._conn.row_factory = sqlite3.Row
        self._conn.executescript(_SCHEMA)
        self._migrate()
        self._conn.commit()
        if self.embedding_enabled:
            self._backfill_embeddings()

    def _migrate(self) -> None:
        columns = {
            row["name"]
            for row in self._conn.execute("PRAGMA table_info(episodes)").fetchall()
        }
        if "embedding" not in columns:  # Phase 1 database
            self._conn.execute(
                "ALTER TABLE episodes ADD COLUMN embedding TEXT NOT NULL DEFAULT ''"
            )

    def _backfill_embeddings(self) -> None:
        rows = self._conn.execute(
            "SELECT id, task, result FROM episodes WHERE embedding = ''"
        ).fetchall()
        for row in rows:
            vector = embed(f"{row['task']} {row['result']}")
            self._conn.execute(
                "UPDATE episodes SET embedding = ? WHERE id = ?",
                (json.dumps(vector), row["id"]),
            )
        if rows:
            self._conn.commit()

    def add(
        self,
        agent: str,
        task: str,
        observation: str = "",
        action: str = "",
        result: str = "",
    ) -> int:
        """Append one episode (secrets redacted) and return its id."""
        task, result = redact(task), redact(result)
        vector = embed(f"{task} {result}") if self.embedding_enabled else {}
        cur = self._conn.execute(
            "INSERT INTO episodes"
            " (ts, agent, task, observation, action, result, embedding)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                time.time(),
                agent,
                task,
                redact(observation),
                redact(action),
                result,
                json.dumps(vector),
            ),
        )
        self._conn.commit()
        return int(cur.lastrowid)

    def recall(self, query: str, limit: int = 5) -> list[dict[str, Any]]:
        """Keyword recall: episodes mentioning a query keyword.

        Falls back to the most recent episodes when the query has no
        usable keywords, so a fresh agent still gets some context.
        """
        words = [w.strip(".,!?;:").lower() for w in query.split()]
        words = [w for w in words if len(w) >= 3]
        if not words:
            return self.recent(limit=limit)
        clauses = " OR ".join(
            "(LOWER(task) LIKE ? OR LOWER(result) LIKE ?)" for _ in words
        )
        params: list[Any] = []
        for word in words:
            like = f"%{word}%"
            params.extend([like, like])
        params.append(limit)
        rows = self._conn.execute(
            f"SELECT * FROM episodes WHERE {clauses} ORDER BY ts DESC, id DESC LIMIT ?",
            params,
        ).fetchall()
        return [dict(row) for row in rows]

    def semantic_recall(
        self, query: str, top_k: int = 3
    ) -> list[dict[str, Any]]:
        """Rank episodes by cosine similarity to ``query``.

        Each hit carries a ``score`` in [0, 1]. With embeddings off,
        or when nothing scores above zero, falls back to keyword
        recall (score 0.0) so callers always get the best available.
        """
        if not self.embedding_enabled:
            return [dict(hit, score=0.0) for hit in self.recall(query, limit=top_k)]
        query_vector = embed(query)
        if not query_vector:
            return [dict(hit, score=0.0) for hit in self.recall(query, limit=top_k)]
        rows = self._conn.execute("SELECT * FROM episodes").fetchall()
        scored: list[dict[str, Any]] = []
        for row in rows:
            try:
                vector = json.loads(row["embedding"] or "{}")
            except json.JSONDecodeError:
                vector = {}
            score = cosine(query_vector, vector)
            if score > 0:
                scored.append(dict(row, score=round(score, 6)))
        scored.sort(key=lambda hit: (-hit["score"], -hit["id"]))
        if not scored:
            return [dict(hit, score=0.0) for hit in self.recall(query, limit=top_k)]
        return scored[:top_k]

    def recent(self, limit: int = 5) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            "SELECT * FROM episodes ORDER BY ts DESC, id DESC LIMIT ?", (limit,)
        ).fetchall()
        return [dict(row) for row in rows]

    def count(self) -> int:
        row = self._conn.execute("SELECT COUNT(*) AS n FROM episodes").fetchone()
        return int(row["n"])

    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> "EpisodicMemory":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()
