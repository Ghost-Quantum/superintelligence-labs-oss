from packages.core import Agent, MockProvider

PLAN = {
    "steps": [
        {"action": "Echo greeting", "tool": "echo",
         "args": {"text": "hello labs"}, "reason": "greet"}
    ]
}


def test_synthesis_llm_answer_and_source(registry):
    provider = MockProvider([PLAN, "Hello! I echoed your greeting."])
    agent = Agent("agent-1", registry=registry, llm_provider=provider)
    result = agent.run("echo hello labs")
    assert result.success is True
    assert result.output == "hello labs"
    assert result.answer == "Hello! I echoed your greeting."
    assert result.answer_source == "llm"
    assert "answer_source=llm" in result.steps[-1].detail


def test_synthesis_default_mock_answer(registry):
    agent = Agent("agent-1", registry=registry, llm_provider=MockProvider())
    result = agent.run("echo hello labs")
    assert result.answer == "Done: hello labs"
    assert result.answer_source == "llm"


def test_synthesis_fallback_without_provider(registry):
    agent = Agent("agent-1", registry=registry)
    result = agent.run("echo hello labs")
    assert result.answer == result.output == "hello labs"
    assert result.answer_source == "fallback"


def test_synthesis_fallback_when_provider_fails_on_answer(registry):
    # Queue has the plan only; the synthesis call raises (empty queue).
    agent = Agent("agent-1", registry=registry, llm_provider=MockProvider([PLAN]))
    result = agent.run("echo hello labs")
    assert result.success is True
    assert result.plan_source == "llm"
    assert result.answer == "hello labs"
    assert result.answer_source == "fallback"


def test_synthesis_fallback_on_empty_llm_answer(registry):
    provider = MockProvider([PLAN, "   "])
    agent = Agent("agent-1", registry=registry, llm_provider=provider)
    result = agent.run("echo hello labs")
    assert result.answer == "hello labs"
    assert result.answer_source == "fallback"


def test_synthesis_prompt_is_secret_redacted(registry, memory):
    captured = {}

    class CapturingProvider:
        def complete(self, messages, json_schema=None):
            if json_schema is not None:
                return MockProvider(PLAN).complete(messages, json_schema=json_schema)
            captured["messages"] = messages
            return "Done, key handled safely."

    agent = Agent(
        "agent-1", registry=registry, memory=memory,
        llm_provider=CapturingProvider(),
    )
    result = agent.run("echo my key sk-1234567890abcd PRIVATE KEY")
    prompt_text = "\n".join(m["content"] for m in captured["messages"])
    assert "sk-1234567890abcd" not in prompt_text
    assert "PRIVATE KEY" not in prompt_text
    assert result.answer_source == "llm"
    stored = memory.recent(limit=1)[0]
    assert "sk-1234567890abcd" not in stored["task"] + stored["result"]


def test_plan_prompt_is_secret_redacted(registry):
    prompts = []

    class CapturingProvider:
        def complete(self, messages, json_schema=None):
            prompts.append("\n".join(m["content"] for m in messages))
            if json_schema is not None:
                return MockProvider(PLAN).complete(
                    messages, json_schema=json_schema
                )
            return "Done."

    agent = Agent("agent-1", registry=registry, llm_provider=CapturingProvider())
    agent.run("echo my key sk-1234567890abcd PRIVATE KEY")
    assert len(prompts) == 2  # plan + synthesis
    for prompt in prompts:
        assert "sk-1234567890abcd" not in prompt
        assert "PRIVATE KEY" not in prompt


def test_synthesis_answer_word_cap(registry):
    long_answer = " ".join(["word"] * 200)
    provider = MockProvider([PLAN, long_answer])
    agent = Agent("agent-1", registry=registry, llm_provider=provider)
    result = agent.run("echo hello labs")
    assert len(result.answer.split()) <= 121  # 120 words + ellipsis token
    assert result.answer.endswith("…")


def test_synthesis_not_called_on_failure(registry):
    calls = {"n": 0}

    class CountingProvider:
        def complete(self, messages, json_schema=None):
            calls["n"] += 1
            return MockProvider(
                {"steps": [{"action": "echo", "tool": "echo",
                            "args": {"wrong": 1}, "reason": "bad args"}]}
            ).complete(messages, json_schema=json_schema)

    agent = Agent("agent-1", registry=registry, llm_provider=CountingProvider())
    result = agent.run("echo hello")
    assert result.success is False
    assert result.answer_source == "fallback"
    assert calls["n"] == 1  # plan only, no synthesis on failure
