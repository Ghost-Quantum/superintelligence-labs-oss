"""Nebius Token Factory adapter: offline, fake transport only."""
import json

import pytest

from packages.core.llm import LLMError
from packages.core.nebius import (
    DEFAULT_NEBIUS_MODEL,
    NEBIUS_BASE_URL,
    NebiusTokenFactoryProvider,
    nebius_provider_from_env,
)
from scripts.smoke_nebius import load_dotenv, main as smoke_main


def _ok_transport(captured):
    def transport(url, headers, body, timeout):
        captured["url"] = url
        captured["headers"] = headers
        captured["payload"] = json.loads(body)
        return 200, json.dumps(
            {"choices": [{"message": {"content": "hello"}}]}
        ).encode()
    return transport


def test_direct_token_factory_endpoint_and_auth():
    captured = {}
    provider = NebiusTokenFactoryProvider(
        api_key="test-key", transport=_ok_transport(captured)
    )
    assert provider.complete([{"role": "user", "content": "hi"}]) == "hello"
    assert captured["url"] == f"{NEBIUS_BASE_URL}/chat/completions"
    assert "tokenfactory.nebius.com" in captured["url"]
    assert captured["headers"]["Authorization"] == "Bearer test-key"
    assert captured["payload"]["model"] == DEFAULT_NEBIUS_MODEL


def test_model_override_and_env(monkeypatch):
    monkeypatch.setenv("NEBIUS_API_KEY", "env-key")
    monkeypatch.setenv("NEBIUS_MODEL", "meta-llama/Meta-Llama-3.1-70B-Instruct")
    provider = nebius_provider_from_env()
    assert provider is not None
    assert provider.model == "meta-llama/Meta-Llama-3.1-70B-Instruct"
    assert provider.base_url == NEBIUS_BASE_URL


def test_no_key_no_provider(monkeypatch):
    monkeypatch.delenv("NEBIUS_API_KEY", raising=False)
    assert nebius_provider_from_env() is None
    provider = NebiusTokenFactoryProvider(api_key="")
    with pytest.raises(LLMError):
        provider.complete([{"role": "user", "content": "hi"}])


def test_key_never_in_error():
    def boom(url, headers, body, timeout):
        return 401, b'{"error":"bad key test-key"}'

    provider = NebiusTokenFactoryProvider(api_key="test-key", transport=boom)
    with pytest.raises(LLMError) as excinfo:
        provider.complete([{"role": "user", "content": "hi"}])
    assert "test-key" not in str(excinfo.value)


def test_smoke_skips_without_key(capsys):
    assert smoke_main(env={}) == 0
    assert "SKIP" in capsys.readouterr().out


def test_smoke_dotenv_loading(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text("NEBIUS_API_KEY=file-key\nNEBIUS_MODEL=m/x\nOTHER=y\n")
    merged = load_dotenv({}, path=env_file)
    assert merged["NEBIUS_API_KEY"] == "file-key"
    assert "OTHER" not in merged
