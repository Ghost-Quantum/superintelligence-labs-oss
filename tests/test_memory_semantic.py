import json

import pytest

from packages.memory import EpisodicMemory, ProfileStore, build_context, cosine, embed


def test_semantic_recall_ranks_related_episode_first(memory):
    memory.add(agent="a", task="echo hello labs greeting", result="hello labs")
    memory.add(agent="a", task="cook rice for dinner", result="rice ready")
    memory.add(agent="a", task="deploy the api server", result="deployed")
    hits = memory.semantic_recall("hello greeting from labs", top_k=2)
    assert hits[0]["task"] == "echo hello labs greeting"
    assert hits[0]["score"] > 0.5
    assert all(hit["score"] > 0 for hit in hits)


def test_semantic_recall_top_k_limit(memory):
    for i in range(5):
        memory.add(agent="a", task=f"hello labs episode {i}", result="hello")
    assert len(memory.semantic_recall("hello labs", top_k=3)) == 3


def test_semantic_recall_falls_back_to_keyword_when_embedding_off():
    mem = EpisodicMemory(":memory:", embedding=False)
    mem.add(agent="a", task="echo hello labs", result="hello labs")
    hits = mem.semantic_recall("hello", top_k=3)
    assert hits and hits[0]["task"] == "echo hello labs"
    assert hits[0]["score"] == 0.0
    mem.close()


def test_embedding_env_off(monkeypatch):
    monkeypatch.setenv("MEMORY_EMBEDDING", "off")
    mem = EpisodicMemory(":memory:")
    assert mem.embedding_enabled is False
    mem.close()


def test_embed_and_cosine_basics():
    assert cosine(embed("hello labs"), embed("hello labs")) == pytest.approx(1.0)
    assert cosine(embed("hello labs"), embed("cook rice")) == 0.0
    assert embed("") == {}


def test_episodic_persists_across_objects(tmp_path):
    path = tmp_path / "memory.db"
    first = EpisodicMemory(path)
    first.add(agent="a", task="echo hello labs", result="hello labs")
    first.close()
    second = EpisodicMemory(path)
    hits = second.semantic_recall("hello labs greeting", top_k=1)
    assert hits[0]["result"] == "hello labs"
    second.close()


def test_profile_structured_sections(tmp_path):
    store = ProfileStore(tmp_path / "profile.json")
    store.remember_fact("operator", "labs operator")
    store.remember_fact("theme", "dark", section="preferences")
    store.remember_fact("goal", "build agent framework", section="goals")
    profile = store.get_profile()
    assert profile["facts"] == {"operator": "labs operator"}
    assert profile["preferences"] == {"theme": "dark"}
    assert profile["goals"] == {"goal": "build agent framework"}
    with pytest.raises(ValueError):
        store.remember_fact("x", "y", section="secrets")


def test_profile_persist_and_forget(tmp_path):
    path = tmp_path / "profile.json"
    store = ProfileStore(path)
    store.remember_fact("goal", "build agent framework", section="goals")
    reloaded = ProfileStore(path)
    assert reloaded.get("goal") == "build agent framework"
    assert reloaded.forget_fact("goal", section="goals") is True
    assert reloaded.forget_fact("goal") is False
    assert ProfileStore(path).get("goal") is None


def test_profile_redacts_secrets_before_storing(tmp_path):
    path = tmp_path / "profile.json"
    store = ProfileStore(path)
    store.remember_fact("api", "sk-1234567890abcd")
    store.remember_fact(
        "key", "-----BEGIN " + "PRIVATE KEY-----\nabc123\n-----END " + "PRIVATE KEY-----"
    )
    store.remember_fact("note", "token=supersecret123 and PRIVATE KEY mention")
    raw = path.read_text(encoding="utf-8")
    assert "sk-1234567890abcd" not in raw
    assert "abc123" not in raw
    assert "supersecret123" not in raw
    assert "PRIVATE KEY" not in raw
    assert "[REDACTED]" in raw


def test_profile_migrates_phase1_flat_json(tmp_path):
    path = tmp_path / "profile.json"
    path.write_text(json.dumps({"name": "labs", "level": 1}), encoding="utf-8")
    store = ProfileStore(path)
    assert store.get_profile()["facts"] == {"name": "labs", "level": 1}
    assert store.all() == {"name": "labs", "level": 1}


def test_context_builder_profile_semantic_and_last_episode(memory, tmp_path):
    memory.add(agent="a", task="echo hello labs greeting", result="hello labs")
    memory.add(agent="a", task="cook rice", result="rice ready")
    profile = ProfileStore(tmp_path / "profile.json")
    profile.remember_fact("goal", "build agent framework", section="goals")
    context = build_context("hello labs", episodic=memory, profile=profile)
    assert "goal: build agent framework" in context
    assert "Relevant past episodes:" in context
    assert "echo hello labs greeting -> hello labs" in context
    assert "Last episode:" in context
    assert "cook rice -> rice ready" in context
    # Deterministic: same inputs, same output.
    assert context == build_context("hello labs", episodic=memory, profile=profile)
