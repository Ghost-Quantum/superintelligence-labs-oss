from packages.core import Agent, MockProvider, plan_with_llm
from packages.core.planner import Plan, PlanStep


def test_agent_multi_step_llm_plan(registry, memory):
    plan = {
        "steps": [
            {"action": "Echo first", "tool": "echo",
             "args": {"text": "hello labs"}, "reason": "greet"},
            {"action": "Echo second", "tool": "echo",
             "args": {"text": "second step"}, "reason": "prove multi-step"},
            {"action": "All steps done", "tool": None, "args": {},
             "reason": "summarize"},
        ]
    }
    agent = Agent(
        "agent-1", registry=registry, memory=memory,
        llm_provider=MockProvider(plan),
    )
    result = agent.run("greet me twice")
    assert result.success is True
    assert result.plan_source == "llm"
    assert result.output == "hello labs\nsecond step\nAll steps done"
    assert result.phases() == ["observe", "plan", "act", "act", "act", "reflect"]
    assert memory.count() == 1


def test_agent_falls_back_on_invalid_json(registry):
    agent = Agent(
        "agent-1", registry=registry, llm_provider=MockProvider("not json {")
    )
    result = agent.run("echo fallback works")
    assert result.success is True
    assert result.output == "fallback works"
    assert result.plan_source == "rule-fallback"


def test_agent_falls_back_when_provider_raises(registry):
    class ExplodingProvider:
        def complete(self, messages, json_schema=None):
            raise RuntimeError("provider down")

    agent = Agent("agent-1", registry=registry, llm_provider=ExplodingProvider())
    result = agent.run("echo still works")
    assert result.success is True
    assert result.output == "still works"
    assert result.plan_source == "rule-fallback"
    assert "provider down" in result.steps[1].detail


def test_agent_falls_back_on_unknown_tool_in_plan(registry):
    plan = {"steps": [{"action": "rm everything", "tool": "rm",
                       "args": {}, "reason": "bad plan"}]}
    agent = Agent(
        "agent-1", registry=registry, llm_provider=MockProvider(plan)
    )
    result = agent.run("echo safe fallback")
    assert result.success is True
    assert result.output == "safe fallback"
    assert result.plan_source == "rule-fallback"


def test_plan_with_llm_no_provider_falls_back():
    plan = plan_with_llm("echo hello", provider=None)
    assert plan.source == "rule-fallback"
    assert plan.steps[0].tool_name == "echo"


def test_agent_empty_plan_fails_cleanly_not_crash():
    class EmptyPlanner:
        def plan(self, task, context=""):
            return Plan(task=task, steps=[])

    result = Agent("agent-1", planner=EmptyPlanner()).run("do something")
    assert result.success is False
    assert "empty plan" in result.output


def test_agent_max_step_guard_truncates_at_five(registry):
    class GreedyPlanner:
        def plan(self, task, context=""):
            return Plan(
                task=task,
                steps=[
                    PlanStep(kind="tool", description=f"echo {i}",
                             tool_name="echo", tool_args={"text": f"step{i}"})
                    for i in range(7)
                ],
            )

    agent = Agent("agent-1", registry=registry, planner=GreedyPlanner())
    result = agent.run("echo many times")
    assert result.phases().count("act") == 5
    assert result.success is False
    assert "truncated" in result.output
    assert "step4" in result.output and "step5" not in result.output


def test_agent_redacts_secret_in_steps_and_memory(registry, memory):
    plan = {
        "steps": [
            {"action": "Echo the key sk-1234567890abcd", "tool": "echo",
             "args": {"text": "sk-1234567890abcd"}, "reason": "r"}
        ]
    }
    agent = Agent(
        "agent-1", registry=registry, memory=memory,
        llm_provider=MockProvider(plan),
    )
    result = agent.run("echo my key")
    for step in result.steps:
        assert "sk-1234567890abcd" not in step.detail
    stored = memory.recent(limit=1)[0]
    assert "sk-1234567890abcd" not in stored["action"]
    assert "sk-1234567890abcd" not in stored["result"]


def test_agent_observe_includes_profile_and_recall(registry, memory, tmp_path):
    from packages.memory import ProfileStore

    memory.add(agent="agent-1", task="echo hello labs", result="hello labs")
    profile = ProfileStore(tmp_path / "profile.json")
    profile.remember_fact("goal", "build agent framework", section="goals")
    agent = Agent(
        "agent-1", registry=registry, memory=memory, profile=profile,
        llm_provider=MockProvider(),
    )
    result = agent.run("echo hello again labs")
    observe_detail = result.steps[0].detail
    assert "build agent framework" in observe_detail
    assert "hello labs" in observe_detail
    assert result.success is True
