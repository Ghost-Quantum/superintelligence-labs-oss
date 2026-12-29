import json

import pytest

from packages.core.llm import (
    LLMError,
    MockProvider,
    OpenAICompatibleProvider,
    PlanValidationError,
    provider_from_env,
    validate_plan,
)

VALID_STEP = {"action": "echo hi", "tool": "echo", "args": {"text": "hi"}, "reason": "r"}


def test_validate_plan_accepts_valid_json():
    plan = validate_plan(json.dumps({"steps": [VALID_STEP]}), known_tools=["echo"])
    assert plan["steps"][0]["tool"] == "echo"
    assert plan["steps"][0]["args"] == {"text": "hi"}


def test_validate_plan_rejects_invalid_json():
    with pytest.raises(PlanValidationError):
        validate_plan("not json {")


def test_validate_plan_rejects_unknown_tool():
    with pytest.raises(PlanValidationError, match="unknown tool"):
        validate_plan({"steps": [VALID_STEP]}, known_tools=["shell"])


def test_validate_plan_rejects_more_than_five_steps():
    with pytest.raises(PlanValidationError, match="max is 5"):
        validate_plan({"steps": [VALID_STEP] * 6}, known_tools=["echo"])


def test_validate_plan_rejects_non_dict_args():
    step = dict(VALID_STEP, args="hi")
    with pytest.raises(PlanValidationError, match="args must be an object"):
        validate_plan({"steps": [step]}, known_tools=["echo"])


def test_validate_plan_rejects_empty_steps_and_extra_keys():
    with pytest.raises(PlanValidationError):
        validate_plan({"steps": []})
    with pytest.raises(PlanValidationError, match="unknown keys"):
        validate_plan({"steps": [VALID_STEP], "surprise": True})
    with pytest.raises(PlanValidationError, match="unknown keys"):
        validate_plan({"steps": [dict(VALID_STEP, extra=1)]})


def test_validate_plan_rejects_bad_action_and_tool_types():
    with pytest.raises(PlanValidationError):
        validate_plan({"steps": [dict(VALID_STEP, action="  ")]})
    with pytest.raises(PlanValidationError):
        validate_plan({"steps": [dict(VALID_STEP, tool=42)]})


def test_mock_provider_default_echo_plan_is_deterministic():
    provider = MockProvider()
    messages = [{"role": "user", "content": "Task: echo hello labs\nContext:\n(none)"}]
    first = provider.complete(messages)
    second = MockProvider().complete(messages)
    assert first == second
    plan = validate_plan(first, known_tools=["echo"])
    assert plan["steps"][0]["args"] == {"text": "hello labs"}


def test_mock_provider_canned_and_queued_responses():
    assert MockProvider("fixed").complete([]) == "fixed"
    queued = MockProvider(["one", {"steps": []}])
    assert queued.complete([]) == "one"
    assert json.loads(queued.complete([])) == {"steps": []}
    with pytest.raises(LLMError):
        queued.complete([])


def test_provider_from_env_none_without_key(monkeypatch):
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    assert provider_from_env() is None
    monkeypatch.setenv("LLM_API_KEY", "test-key-not-real")
    provider = provider_from_env()
    assert isinstance(provider, OpenAICompatibleProvider)


def _ok_body(content="hello from provider"):
    return json.dumps(
        {"choices": [{"message": {"content": content}}]}
    ).encode()


def test_openai_provider_success_with_fake_transport():
    seen = {}

    def transport(url, headers, body, timeout):
        seen["url"] = url
        seen["auth"] = headers["Authorization"]
        seen["payload"] = json.loads(body)
        return 200, _ok_body()

    provider = OpenAICompatibleProvider(
        base_url="https://example.invalid/v1",
        api_key="test-key-not-real",
        model="test-model",
        transport=transport,
        sleep=lambda _: None,
    )
    assert provider.complete([{"role": "user", "content": "hi"}]) == "hello from provider"
    assert seen["url"] == "https://example.invalid/v1/chat/completions"
    assert seen["payload"]["model"] == "test-model"


def test_openai_provider_retries_5xx_then_succeeds():
    attempts = {"n": 0}

    def transport(url, headers, body, timeout):
        attempts["n"] += 1
        if attempts["n"] < 3:
            return 503, b"busy"
        return 200, _ok_body("recovered")

    provider = OpenAICompatibleProvider(
        api_key="test-key-not-real", transport=transport, sleep=lambda _: None
    )
    assert provider.complete([]) == "recovered"
    assert attempts["n"] == 3  # first attempt + max 2 retries


def test_openai_provider_no_retry_on_4xx_and_no_key_leak():
    attempts = {"n": 0}

    def transport(url, headers, body, timeout):
        attempts["n"] += 1
        return 401, b"bad key test-key-not-real"

    provider = OpenAICompatibleProvider(
        api_key="test-key-not-real", transport=transport, sleep=lambda _: None
    )
    with pytest.raises(LLMError) as excinfo:
        provider.complete([])
    assert attempts["n"] == 1
    assert "test-key-not-real" not in str(excinfo.value)


def test_openai_provider_missing_key_and_network_failure():
    with pytest.raises(LLMError, match="LLM_API_KEY"):
        OpenAICompatibleProvider(api_key="").complete([])

    def transport(url, headers, body, timeout):
        raise OSError("connection refused")

    provider = OpenAICompatibleProvider(
        api_key="test-key-not-real", transport=transport, sleep=lambda _: None
    )
    with pytest.raises(LLMError, match="after 3 attempts"):
        provider.complete([])
