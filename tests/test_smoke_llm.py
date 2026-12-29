"""Offline smoke-script tests: fake transport only, zero network.

The real smoke run is manual (scripts/smoke_llm.py with env set);
it is deliberately not executed by pytest.
"""
import json
import os

import pytest

from scripts.smoke_llm import main

ENV = {
    "LLM_API_KEY": "test-key-not-real",
    "LLM_BASE_URL": "https://example.invalid/v1",
    "LLM_MODEL": "test-model",
}
PLAN_JSON = json.dumps(
    {"steps": [{"action": "Echo greeting", "tool": "echo",
                "args": {"text": "hello from the smoke test"}, "reason": "smoke"}]}
)


def _body(content):
    return json.dumps({"choices": [{"message": {"content": content}}]}).encode()


def test_smoke_skips_cleanly_without_env(capsys):
    assert main(env={}) == 0
    out = capsys.readouterr().out
    assert "SKIP" in out
    assert "LLM_API_KEY" in out


def test_smoke_skips_with_partial_env(capsys):
    assert main(env={"LLM_API_KEY": "x"}) == 0
    assert "LLM_BASE_URL" in capsys.readouterr().out


@pytest.mark.skipif(
    not os.environ.get("LLM_API_KEY"),
    reason="real-env shape check only; transport stays fake/offline",
)
def test_smoke_env_shape_with_fake_transport(capsys):
    # Even when a real key exists in the environment, the injected
    # transport means this test never touches the network.
    def transport(url, headers, body, timeout):
        payload = json.loads(body)
        if payload.get("response_format"):
            return 200, _body(PLAN_JSON)
        return 200, _body("Hello from the smoke test.")

    assert main(env=ENV, transport=transport) == 0


def test_smoke_success_with_fake_transport(capsys):
    calls = []

    def transport(url, headers, body, timeout):
        calls.append((url, timeout))
        payload = json.loads(body)
        if payload.get("response_format"):
            return 200, _body(PLAN_JSON)
        return 200, _body("Hello from the smoke test, all good.")

    assert main(env=ENV, transport=transport) == 0
    out = capsys.readouterr().out
    assert "plan_source   : llm" in out
    assert "answer_source : llm" in out
    assert "PASS" in out
    assert "test-key-not-real" not in out
    assert len(calls) == 2  # one plan request + one synthesis request
    assert all(timeout == 20.0 for _url, timeout in calls)


def test_smoke_failure_on_http_error_no_key_leak(capsys):
    def transport(url, headers, body, timeout):
        return 401, b"bad key test-key-not-real"

    assert main(env=ENV, transport=transport) == 1
    out = capsys.readouterr().out
    assert "FAIL" in out
    assert "test-key-not-real" not in out


def test_smoke_failure_on_invalid_plan_json(capsys):
    def transport(url, headers, body, timeout):
        payload = json.loads(body)
        if payload.get("response_format"):
            return 200, _body("this is not json {")
        return 200, _body("Some answer.")

    assert main(env=ENV, transport=transport) == 1
    out = capsys.readouterr().out
    assert "plan_source   : rule-fallback" in out
    assert "FAIL" in out
