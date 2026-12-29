"""A single ReAct agent: observe -> plan -> act -> reflect.

Dependencies are duck-typed and optional:
- ``registry``: anything with ``call(name, **kwargs)`` (see packages.tools)
- ``memory``: anything with ``recall``/``semantic_recall`` and ``add``
  (see packages.memory.EpisodicMemory)
- ``profile``: anything with ``get_profile()`` or ``all()``
- ``llm_provider``: anything with ``complete(messages, json_schema=...)``;
  when set, planning goes through ``plan_with_llm`` (which itself
  falls back to rule-based on any provider failure) and the final
  answer is synthesized by the LLM (``answer_source="llm"``), with a
  deterministic combined-output fallback on any failure
With none of them, the agent still answers directly, which keeps core
importable and testable on its own. Execution is capped at 5 steps /
5 tool calls per run; failures are reported, never raised.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from packages.core.planner import Plan, RuleBasedPlanner, plan_with_llm
from packages.core.safety import SafetyError, SafetyPolicy, redact

MAX_STEPS_PER_RUN = 5
MAX_TOOL_CALLS_PER_RUN = 5


@dataclass
class StepRecord:
    phase: str  # observe | plan | act | reflect
    detail: str


@dataclass
class AgentResult:
    agent: str
    task: str
    output: str  # deterministic combined step outputs
    success: bool
    steps: list[StepRecord] = field(default_factory=list)
    plan_source: str = "rule"
    answer: str = ""  # final natural answer (== output on fallback)
    answer_source: str = "fallback"  # llm | fallback

    def phases(self) -> list[str]:
        return [s.phase for s in self.steps]


class Agent:
    def __init__(
        self,
        name: str = "agent-1",
        planner: Any | None = None,
        registry: Any | None = None,
        memory: Any | None = None,
        safety: SafetyPolicy | None = None,
        llm_provider: Any | None = None,
        profile: Any | None = None,
    ) -> None:
        self.name = name
        self.planner = planner or RuleBasedPlanner()
        self.registry = registry
        self.memory = memory
        self.safety = safety or SafetyPolicy()
        self.llm_provider = llm_provider
        self.profile = profile

    # -- ReAct phases -------------------------------------------------
    def observe(self, task: str) -> str:
        """Profile + recalled episodes as context, if attached."""
        if self.memory is None and self.profile is None:
            return ""
        # Lazy import: packages.memory depends on core.safety, so a
        # top-level import here would be circular.
        from packages.memory.context_builder import build_context

        return build_context(task, episodic=self.memory, profile=self.profile)

    def plan(self, task: str, context: str = "") -> Plan:
        if self.llm_provider is not None:
            tools_schema = (
                self.registry.describe()
                if self.registry is not None and hasattr(self.registry, "describe")
                else []
            )
            return plan_with_llm(
                task,
                context=context,
                tools_schema=tools_schema,
                provider=self.llm_provider,
            )
        return self.planner.plan(task, context=context)

    def act(self, step: Any) -> str:
        if step.kind == "tool":
            self.safety.check_tool(step.tool_name)
            if self.registry is None:
                raise SafetyError(
                    f"step needs tool {step.tool_name!r} but no registry attached"
                )
            return str(self.registry.call(step.tool_name, **step.tool_args))
        prefix = "Answer directly: "
        if step.description.startswith(prefix):
            return f"{self.name} handled: {step.description[len(prefix):]}"
        return step.description

    @staticmethod
    def reflect(output: str, success: bool) -> str:
        if success and output.strip():
            return "goal met: non-empty result produced"
        if success:
            return "result empty: treat as incomplete"
        return "step failed: report failure, do not retry blindly"

    # -- answer synthesis ----------------------------------------------
    def synthesize(self, context: dict[str, Any]) -> str:
        """Final natural answer for a finished run (see
        :meth:`synthesize_with_source` for the source label)."""
        answer, _source = self.synthesize_with_source(context)
        return answer

    def synthesize_with_source(
        self, context: dict[str, Any]
    ) -> tuple[str, str]:
        """Synthesize the final answer; never raises.

        ``context`` keys: ``task``, ``steps`` (list of
        ``(description, output)`` pairs), ``context`` (profile +
        recalled memory text), ``fallback`` (deterministic combined
        output). With a provider, asks the LLM for a natural answer
        (max ~120 words, same language as the task); the prompt is
        secret-redacted before it leaves the process. Any provider
        failure, timeout, or empty reply returns the fallback.
        Returns ``(answer, "llm" | "fallback")``.
        """
        fallback = str(context.get("fallback", ""))
        if self.llm_provider is None:
            return fallback, "fallback"
        task = redact(str(context.get("task", "")))
        step_lines = []
        for description, step_output in context.get("steps", []):
            step_lines.append(
                f"- {redact(str(description))} -> {redact(str(step_output))}"
            )
        profile_memory = redact(str(context.get("context", ""))) or "(none)"
        messages = [
            {
                "role": "system",
                "content": (
                    "Write the final answer (FINAL_ANSWER) for the user: "
                    "natural, at most 120 words, in the same language as "
                    "the task. Use only the step results; do not invent "
                    "facts. Reply with the answer only."
                ),
            },
            {
                "role": "user",
                "content": (
                    f"Task: {task}\n"
                    f"Step results:\n" + ("\n".join(step_lines) or "(none)") + "\n"
                    f"Profile and recalled memory:\n{profile_memory}"
                ),
            },
        ]
        try:
            raw = self.llm_provider.complete(messages)
        except Exception:
            return fallback, "fallback"
        answer = redact(str(raw)).strip()
        if not answer:
            return fallback, "fallback"
        words = answer.split()
        if len(words) > 120:
            answer = " ".join(words[:120]).rstrip() + "…"
        return answer, "llm"

    # -- main loop ----------------------------------------------------
    def run(self, task: str) -> AgentResult:
        task = self.safety.check_task(task)
        records: list[StepRecord] = []

        context = self.observe(task)
        records.append(
            StepRecord("observe", redact(context) or "no prior memory recalled")
        )

        plan = self.plan(task, context=context)
        plan_detail = "; ".join(redact(s.description) for s in plan.steps) or "empty plan"
        if plan.source == "rule-fallback" and plan.fallback_reason:
            plan_detail += f" [fallback: {redact(plan.fallback_reason)}]"
        records.append(StepRecord("plan", plan_detail))

        outputs: list[str] = []
        step_results: list[tuple[str, str]] = []
        success = True
        failure_reason = ""
        if not plan.steps:
            success = False
            failure_reason = "empty plan: no valid steps to execute"
            records.append(StepRecord("act", f"error: {failure_reason}"))
        else:
            truncated = len(plan.steps) > MAX_STEPS_PER_RUN
            tool_calls = 0
            for index, step in enumerate(plan.steps[:MAX_STEPS_PER_RUN]):
                try:
                    self.safety.check_step_budget(index)
                    if step.kind == "tool":
                        tool_calls += 1
                        if tool_calls > MAX_TOOL_CALLS_PER_RUN:
                            raise SafetyError(
                                f"tool call budget exceeded: max {MAX_TOOL_CALLS_PER_RUN}"
                            )
                    step_output = self.act(step)
                    outputs.append(step_output)
                    step_results.append((step.description, step_output))
                    records.append(StepRecord("act", redact(step_output)))
                except Exception as exc:  # tool/policy failure is data, not a crash
                    success = False
                    failure_reason = redact(str(exc))
                    records.append(StepRecord("act", f"error: {failure_reason}"))
                    break
            if truncated and success:
                success = False
                failure_reason = (
                    f"plan truncated: {len(plan.steps)} steps exceeds "
                    f"max {MAX_STEPS_PER_RUN} per run"
                )

        output = "\n".join(o for o in outputs if o != "")
        if not success:
            output = f"{output}\nerror: {failure_reason}".strip() if output else f"error: {failure_reason}"
        if success and not output.strip():
            success = False
            output = "error: empty result"
        if success:
            answer, answer_source = self.synthesize_with_source(
                {
                    "task": task,
                    "steps": step_results,
                    "context": context,
                    "fallback": output,
                }
            )
        else:
            answer, answer_source = output, "fallback"
        reflection = self.reflect(output, success)
        if not success and failure_reason:
            reflection += f" ({failure_reason})"
        reflection += f"; answer_source={answer_source}"
        records.append(StepRecord("reflect", redact(reflection)))

        result = AgentResult(
            agent=self.name,
            task=task,
            output=output,
            success=success,
            steps=records,
            plan_source=plan.source,
            answer=answer,
            answer_source=answer_source,
        )
        self._remember(result, context)
        return result

    def _remember(self, result: AgentResult, context: str) -> None:
        if self.memory is None:
            return
        self.memory.add(
            agent=self.name,
            task=redact(result.task),
            observation=redact(context),
            action="; ".join(
                s.detail for s in result.steps if s.phase in ("plan", "act")
            ),
            result=redact(result.answer or result.output),
        )
