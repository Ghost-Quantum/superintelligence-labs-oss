"""LLM providers: one interface, a real HTTP client, and a mock.

- ``LLMProvider``: ``complete(messages, json_schema=None) -> str``
- ``OpenAICompatibleProvider``: POSTs to ``{LLM_BASE_URL}/chat/completions``
  with ``LLM_API_KEY`` / ``LLM_MODEL`` from the environment. Stdlib
  ``urllib`` only, bounded retries, secrets never logged or raised.
- ``MockProvider``: deterministic, offline, for tests and the demo.

Plan JSON produced by a provider is validated strictly by
:func:`validate_plan` before anything executes it.
"""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from typing import Any, Callable, Protocol

from packages.core.safety import redact

MAX_PLAN_STEPS = 5

PLAN_JSON_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["steps"],
    "additionalProperties": False,
    "properties": {
        "steps": {
            "type": "array",
            "minItems": 1,
            "maxItems": MAX_PLAN_STEPS,
            "items": {
                "type": "object",
                "required": ["action", "tool", "args", "reason"],
                "additionalProperties": False,
                "properties": {
                    "action": {"type": "string"},
                    "tool": {"type": ["string", "null"]},
                    "args": {"type": "object"},
                    "reason": {"type": "string"},
                },
            },
        }
    },
}


class LLMError(RuntimeError):
    """Provider failure. Messages are redacted; never contains a key."""


class PlanValidationError(ValueError):
    """The provider returned a plan that does not match the schema."""


class LLMProvider(Protocol):
    def complete(
        self,
        messages: list[dict[str, str]],
        json_schema: dict[str, Any] | None = None,
    ) -> str:
        """Return the model's reply text for ``messages``."""
        ...


def validate_plan(
    raw: str | dict[str, Any],
    known_tools: set[str] | list[str] | None = None,
    max_steps: int = MAX_PLAN_STEPS,
) -> dict[str, Any]:
    """Validate raw plan JSON strictly; return the normalized dict.

    Rejects: non-JSON, non-object top level, extra keys, missing/empty
    ``steps``, more than ``max_steps`` steps, non-string/empty
    ``action``, ``tool`` that is neither string nor null, unknown
    tools (when ``known_tools`` is given), non-dict ``args``, and
    non-string ``reason``.
    """
    if isinstance(raw, str):
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise PlanValidationError(f"plan is not valid JSON: {exc.msg}") from None
    else:
        data = raw
    if not isinstance(data, dict):
        raise PlanValidationError("plan must be a JSON object")
    extra = set(data) - {"steps"}
    if extra:
        raise PlanValidationError(f"plan has unknown keys: {sorted(extra)}")
    steps = data.get("steps")
    if not isinstance(steps, list) or not steps:
        raise PlanValidationError("plan.steps must be a non-empty list")
    if len(steps) > max_steps:
        raise PlanValidationError(
            f"plan has {len(steps)} steps, max is {max_steps}"
        )
    known = set(known_tools) if known_tools is not None else None
    normalized: list[dict[str, Any]] = []
    for i, step in enumerate(steps):
        if not isinstance(step, dict):
            raise PlanValidationError(f"step {i} must be an object")
        extra = set(step) - {"action", "tool", "args", "reason"}
        if extra:
            raise PlanValidationError(f"step {i} has unknown keys: {sorted(extra)}")
        action = step.get("action")
        if not isinstance(action, str) or not action.strip():
            raise PlanValidationError(f"step {i}.action must be a non-empty string")
        tool = step.get("tool")
        if tool is not None and not isinstance(tool, str):
            raise PlanValidationError(f"step {i}.tool must be a string or null")
        if tool is not None and known is not None and tool not in known:
            raise PlanValidationError(f"step {i} uses unknown tool: {tool!r}")
        args = step.get("args", {})
        if not isinstance(args, dict):
            raise PlanValidationError(f"step {i}.args must be an object")
        reason = step.get("reason", "")
        if not isinstance(reason, str):
            raise PlanValidationError(f"step {i}.reason must be a string")
        normalized.append(
            {"action": action.strip(), "tool": tool, "args": args, "reason": reason}
        )
    return {"steps": normalized}


class MockProvider:
    """Deterministic offline provider.

    - ``MockProvider()``: derives a simple plan from the task in the
      prompt (``echo X`` -> one echo tool step, else one answer step).
    - ``MockProvider(response)``: always returns ``response``
      (dicts are JSON-encoded).
    - ``MockProvider([r1, r2, ...])``: returns queued responses in
      order; raises :class:`LLMError` when the queue is empty.
    """

    def __init__(
        self,
        responses: str | dict[str, Any] | list[str | dict[str, Any]] | None = None,
    ) -> None:
        self._queue: list[str] | None = None
        self._fixed: str | None = None
        if isinstance(responses, list):
            self._queue = [self._encode(r) for r in responses]
        elif responses is not None:
            self._fixed = self._encode(responses)
        self.calls: list[list[dict[str, str]]] = []

    @staticmethod
    def _encode(response: str | dict[str, Any]) -> str:
        return response if isinstance(response, str) else json.dumps(response)

    def complete(
        self,
        messages: list[dict[str, str]],
        json_schema: dict[str, Any] | None = None,
    ) -> str:
        self.calls.append(messages)
        if self._queue is not None:
            if not self._queue:
                raise LLMError("MockProvider response queue is empty")
            return self._queue.pop(0)
        if self._fixed is not None:
            return self._fixed
        if any("FINAL_ANSWER" in m.get("content", "") for m in messages):
            return self._synthesize_answer(messages)
        task = self._extract_task(messages)
        lowered = task.lower()
        for prefix in ("echo:", "echo "):
            if lowered.startswith(prefix):
                text = task[len(prefix):].strip()
                plan = {
                    "steps": [
                        {
                            "action": f"Echo the requested text: {text!r}",
                            "tool": "echo",
                            "args": {"text": text},
                            "reason": "task asks to echo text",
                        }
                    ]
                }
                return json.dumps(plan)
        plan = {
            "steps": [
                {
                    "action": f"Answer directly: {task}",
                    "tool": None,
                    "args": {},
                    "reason": "no tool needed for a direct answer",
                }
            ]
        }
        return json.dumps(plan)

    @staticmethod
    def _synthesize_answer(messages: list[dict[str, str]]) -> str:
        """Deterministic natural answer from the step results."""
        results: list[str] = []
        for message in messages:
            in_results = False
            for line in message.get("content", "").splitlines():
                if line.startswith("Step results:"):
                    in_results = True
                    continue
                if in_results:
                    if line.startswith("Profile and recalled memory:"):
                        break
                    if line.startswith("- ") and " -> " in line:
                        results.append(line.split(" -> ", 1)[1].strip())
        if not results:
            return "Done."
        return "Done: " + "; ".join(results)

    @staticmethod
    def _extract_task(messages: list[dict[str, str]]) -> str:
        for message in reversed(messages):
            content = message.get("content", "")
            for line in content.splitlines():
                if line.lower().startswith("task:"):
                    return line.split(":", 1)[1].strip()
            if content.strip():
                return content.strip()
        return ""


# transport(url, headers, body_bytes, timeout) -> (status, body_bytes)
Transport = Callable[[str, dict[str, str], bytes, float], tuple[int, bytes]]


def _urllib_transport(
    url: str, headers: dict[str, str], body: bytes, timeout: float
) -> tuple[int, bytes]:
    request = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()


class OpenAICompatibleProvider:
    """Chat-completions client for any OpenAI-compatible endpoint.

    Config falls back to ``LLM_BASE_URL`` / ``LLM_API_KEY`` /
    ``LLM_MODEL`` / ``LLM_TIMEOUT_SECONDS`` / ``LLM_MAX_RETRIES``.
    ``max_retries`` counts retries after the first attempt (default
    2, so at most 3 attempts), only for network errors and HTTP 5xx.
    The API key is sent in the Authorization header and never
    appears in errors or logs.
    """

    def __init__(
        self,
        base_url: str | None = None,
        api_key: str | None = None,
        model: str | None = None,
        timeout: float | None = None,
        max_retries: int | None = None,
        transport: Transport | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.base_url = (base_url or os.environ.get("LLM_BASE_URL") or "https://api.openai.com/v1").rstrip("/")
        self.api_key = api_key if api_key is not None else os.environ.get("LLM_API_KEY", "")
        self.model = model or os.environ.get("LLM_MODEL") or "gpt-4o-mini"
        if timeout is None:
            try:
                timeout = float(os.environ.get("LLM_TIMEOUT_SECONDS", "30"))
            except ValueError:
                timeout = 30.0
        self.timeout = timeout
        if max_retries is None:
            try:
                max_retries = int(os.environ.get("LLM_MAX_RETRIES", "2"))
            except ValueError:
                max_retries = 2
        self.max_retries = max(0, max_retries)
        self._transport = transport or _urllib_transport
        self._sleep = sleep

    def complete(
        self,
        messages: list[dict[str, str]],
        json_schema: dict[str, Any] | None = None,
    ) -> str:
        if not self.api_key:
            raise LLMError("LLM_API_KEY is not set")
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": 0,
        }
        if json_schema is not None:
            payload["response_format"] = {"type": "json_object"}
        body = json.dumps(payload).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.api_key}",
        }
        url = f"{self.base_url}/chat/completions"
        last_error = "unknown error"
        for attempt in range(self.max_retries + 1):
            if attempt:
                self._sleep(min(0.5 * attempt, 2.0))
            try:
                status, raw = self._transport(url, headers, body, self.timeout)
            except Exception as exc:  # network/timeout: retryable
                last_error = redact(f"network error: {exc}")
                continue
            if status >= 500:
                last_error = f"provider HTTP {status}"
                continue
            if status != 200:
                detail = redact(raw[:200].decode("utf-8", errors="replace"))
                if self.api_key:
                    detail = detail.replace(self.api_key, "[REDACTED]")
                raise LLMError(f"provider HTTP {status}: {detail}")
            return self._parse_content(raw)
        if self.api_key:
            last_error = last_error.replace(self.api_key, "[REDACTED]")
        raise LLMError(
            f"provider failed after {self.max_retries + 1} attempts: {last_error}"
        )

    @staticmethod
    def _parse_content(raw: bytes) -> str:
        try:
            data = json.loads(raw.decode("utf-8"))
            content = data["choices"][0]["message"]["content"]
        except Exception:
            raise LLMError("provider returned an unexpected response shape") from None
        if not isinstance(content, str):
            raise LLMError("provider returned non-text content")
        return content


def provider_from_env() -> OpenAICompatibleProvider | None:
    """Real provider when ``LLM_API_KEY`` is set, else ``None``.

    ``None`` is the signal for the agent to fall back to the
    rule-based planner — no crash, no network.
    """
    if not os.environ.get("LLM_API_KEY"):
        return None
    return OpenAICompatibleProvider()
