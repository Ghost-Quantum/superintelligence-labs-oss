"""Memory: SQLite episodic log with local embeddings, structured
JSON profile, deterministic context builder.

Embeddings are bag-of-words TF vectors with cosine similarity —
lexical, offline, no vector DB. ``semantic_recall`` is the seam
where a neural embedding store can plug in later.
"""
from packages.memory.context_builder import build_context
from packages.memory.episodic import EpisodicMemory, cosine, embed, tokenize
from packages.memory.profile import ProfileStore

__all__ = [
    "EpisodicMemory",
    "ProfileStore",
    "build_context",
    "cosine",
    "embed",
    "tokenize",
]
