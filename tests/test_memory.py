from packages.memory import ProfileStore, build_context


def test_episodic_add_and_recall(memory):
    episode_id = memory.add(agent="a", task="echo hello labs", result="hello labs")
    assert episode_id >= 1
    assert memory.count() == 1
    hits = memory.recall("hello")
    assert len(hits) == 1
    assert hits[0]["task"] == "echo hello labs"


def test_episodic_recall_miss_returns_empty(memory):
    memory.add(agent="a", task="echo hello", result="hello")
    assert memory.recall("nonexistentkeyword") == []


def test_episodic_redacts_secrets_before_storing(memory):
    memory.add(agent="a", task="use api_key=supersecret123 now", result="ok")
    stored = memory.recent(limit=1)[0]
    assert "supersecret123" not in stored["task"]
    assert "[REDACTED]" in stored["task"]


def test_profile_persists_and_reloads(tmp_path):
    path = tmp_path / "profile.json"
    store = ProfileStore(path)
    store.set("name", "labs")
    store.update({"lang": "id", "level": 1})
    reloaded = ProfileStore(path)
    assert reloaded.get("name") == "labs"
    assert reloaded.all() == {"name": "labs", "lang": "id", "level": 1}
    assert reloaded.delete("level") is True
    assert reloaded.delete("level") is False
    assert ProfileStore(path).get("level") is None


def test_context_builder_combines_profile_and_episodes(memory, tmp_path):
    memory.add(agent="a", task="echo hello labs", result="hello labs")
    profile = ProfileStore(tmp_path / "profile.json")
    profile.set("name", "labs")
    context = build_context("hello again", episodic=memory, profile=profile)
    assert "name: labs" in context
    assert "echo hello labs -> hello labs" in context


def test_context_builder_empty_when_no_sources():
    assert build_context("anything") == ""
