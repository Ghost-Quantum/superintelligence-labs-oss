import pytest

from packages.core import (
    Agent,
    Orchestrator,
    RuleBasedPlanner,
    SafetyError,
    SafetyPolicy,
    redact,
)


def test_planner_echo_task_becomes_tool_step():
    plan = RuleBasedPlanner().plan("echo hello labs")
    assert len(plan) == 1
    assert plan.steps[0].kind == "tool"
    assert plan.steps[0].tool_name == "echo"
    assert plan.steps[0].tool_args == {"text": "hello labs"}


def test_planner_plain_task_becomes_answer_step():
    plan = RuleBasedPlanner().plan("summarize the roadmap")
    assert plan.steps[0].kind == "answer"


def test_agent_direct_answer_without_tools_or_memory():
    result = Agent("agent-1").run("summarize the roadmap")
    assert result.success is True
    assert "summarize the roadmap" in result.output
    assert result.phases() == ["observe", "plan", "act", "reflect"]


def test_agent_echo_task_uses_tool_and_remembers(registry, memory):
    agent = Agent("agent-1", registry=registry, memory=memory)
    result = agent.run("echo hello labs")
    assert result.success is True
    assert result.output == "hello labs"
    assert memory.count() == 1
    assert memory.recall("hello")[0]["result"] == "hello labs"


def test_agent_tool_step_without_registry_fails_cleanly():
    result = Agent("agent-1").run("echo hello")
    assert result.success is False
    assert "no registry" in result.output


def test_orchestrator_routing_and_errors():
    orchestrator = Orchestrator()
    orchestrator.register(Agent("agent-1"))
    assert orchestrator.list_agents() == ["agent-1"]
    assert orchestrator.run("agent-1", "do a thing").success is True
    with pytest.raises(ValueError):
        orchestrator.register(Agent("agent-1"))
    with pytest.raises(KeyError):
        orchestrator.run("ghost", "do a thing")


def test_safety_rejects_empty_task():
    with pytest.raises(SafetyError):
        Agent("agent-1").run("   ")


def test_safety_tool_allowlist_blocks_unlisted_tool(registry):
    agent = Agent(
        "agent-1",
        registry=registry,
        safety=SafetyPolicy(allowed_tools={"shell"}),
    )
    result = agent.run("echo hello")
    assert result.success is False
    assert "not allowed" in result.output


def test_redact_removes_secrets():
    text = "api_key=supersecret123 Authorization: Bearer abc.def-123 sk-1234567890abcd"
    cleaned = redact(text)
    assert "supersecret123" not in cleaned
    assert "abc.def-123" not in cleaned
    assert "sk-1234567890abcd" not in cleaned
    assert "[REDACTED]" in cleaned
