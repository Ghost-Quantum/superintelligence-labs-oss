from packages.core import MockProvider
from packages.sdk import MemoryHit, Profile, RunResult, SuperIntelligenceLab


def test_sdk_run_fallback_without_provider(tmp_path, monkeypatch):
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    with SuperIntelligenceLab(base_dir=tmp_path / "lab") as lab:
        result = lab.run("echo hello labs")
    assert result["success"] is True
    assert result["output"] == "hello labs"
    assert result["answer"] == "hello labs"
    assert result["plan_source"] == "rule"
    assert result["answer_source"] == "fallback"


def test_sdk_run_with_mock_provider_synthesizes(tmp_path):
    lab = SuperIntelligenceLab(base_dir=tmp_path / "lab", provider=MockProvider())
    result = lab.run("echo hello labs")
    lab.close()
    assert result["plan_source"] == "llm"
    assert result["answer_source"] == "llm"
    assert result["answer"] == "Done: hello labs"


def test_sdk_recall_across_sessions(tmp_path):
    base = tmp_path / "lab"
    lab1 = SuperIntelligenceLab(base_dir=base, provider=MockProvider())
    lab1.run("echo hello superintelligence labs greeting")
    lab1.close()
    lab2 = SuperIntelligenceLab(base_dir=base, provider=MockProvider())
    hits = lab2.recall("hello greeting labs", top_k=3)
    lab2.close()
    assert hits
    assert "hello" in hits[0]["task"]
    assert hits[0]["score"] > 0


def test_sdk_profile_persist_across_sessions(tmp_path):
    base = tmp_path / "lab"
    lab1 = SuperIntelligenceLab(base_dir=base, provider=MockProvider())
    lab1.remember("operator", "labs operator")
    lab1.remember("goal", "build an agent framework", section="goals")
    lab1.close()
    lab2 = SuperIntelligenceLab(base_dir=base, provider=MockProvider())
    profile = lab2.profile()
    lab2.close()
    assert profile["facts"]["operator"] == "labs operator"
    assert profile["goals"]["goal"] == "build an agent framework"
    assert profile["preferences"] == {}


def test_sdk_forget(tmp_path):
    lab = SuperIntelligenceLab(base_dir=tmp_path / "lab", provider=MockProvider())
    lab.remember("goal", "build an agent framework", section="goals")
    assert lab.forget("goal") is True
    assert lab.forget("goal") is False
    assert lab.profile()["goals"] == {}
    lab.close()


def test_sdk_redacts_secret_via_remember_and_run(tmp_path):
    base = tmp_path / "lab"
    lab = SuperIntelligenceLab(base_dir=base, provider=MockProvider())
    lab.remember("api", "sk-1234567890abcd PRIVATE KEY")
    result = lab.run("echo sk-1234567890abcd")
    hits = lab.recall("echo", top_k=3)
    lab.close()
    profile_raw = (base / "profile.json").read_text(encoding="utf-8")
    assert "sk-1234567890abcd" not in profile_raw
    assert "PRIVATE KEY" not in profile_raw
    assert "sk-1234567890abcd" not in str(hits)
    # The raw tool output echoes what the user typed; the synthesized
    # answer and everything persisted are redacted.
    assert "sk-1234567890abcd" not in result["answer"]


def test_sdk_creates_base_dir_and_files(tmp_path):
    base = tmp_path / "nested" / "lab"
    lab = SuperIntelligenceLab(base_dir=base, provider=MockProvider())
    lab.remember("name", "labs")
    lab.run("echo hello")
    lab.close()
    assert (base / "memory.db").exists()
    assert (base / "profile.json").exists()


def test_sdk_types_to_dict():
    run = RunResult(
        task="t", output="o", answer="a",
        plan_source="llm", answer_source="llm", success=True,
    )
    assert run.to_dict()["answer"] == "a"
    hit = MemoryHit(task="t", result="r", score=0.5, agent="agent-1")
    assert hit.to_dict()["score"] == 0.5
    profile = Profile.from_dict({"facts": {"name": "labs"}})
    assert profile.to_dict() == {
        "facts": {"name": "labs"}, "preferences": {}, "goals": {}
    }


def test_sdk_run_result_keys(tmp_path):
    lab = SuperIntelligenceLab(base_dir=tmp_path / "lab", provider=MockProvider())
    result = lab.run("summarize the roadmap")
    lab.close()
    assert set(result) == {
        "task", "output", "answer", "plan_source", "answer_source", "success"
    }
    assert result["success"] is True
