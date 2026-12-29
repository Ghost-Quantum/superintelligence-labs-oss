"""Demo: two sessions, one database — memory survives the restart.

Session 1: multi-step plan from a MockProvider (tool echo + answer),
           saves facts to the structured profile.
Session 2: brand-new agent/memory/profile objects on the same files;
           shows profile + episodic recall across sessions.

Run from the repo root:

    python3 -m examples.demo
"""
from __future__ import annotations

import tempfile
from pathlib import Path

from packages.core import Agent, MockProvider, Orchestrator
from packages.memory import EpisodicMemory, ProfileStore
from packages.tools import build_default_registry

SESSION1_PLAN = {
    "steps": [
        {
            "action": "Echo the greeting",
            "tool": "echo",
            "args": {"text": "hello superintelligence labs"},
            "reason": "greet and prove the tool path",
        },
        {
            "action": "Session 1 complete: greeting echoed, profile fact saved",
            "tool": None,
            "args": {},
            "reason": "summarize the multi-step run",
        },
    ]
}


def _print_result(result) -> None:
    print(f"agent   : {result.agent} (plan: {result.plan_source})")
    print(f"task    : {result.task}")
    for step in result.steps:
        print(f"  {step.phase:<8} {step.detail}")
    print(f"output  : {result.output}")
    print(f"success : {result.success}")


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="superintelligence-labs-") as tmp:
        db_path = Path(tmp) / "memory.db"
        profile_path = Path(tmp) / "profile.json"

        print("=== Session 1: multi-step MockProvider plan + save profile ===")
        memory1 = EpisodicMemory(db_path)
        profile1 = ProfileStore(profile_path)
        profile1.remember_fact("operator", "labs operator")
        profile1.remember_fact(
            "goal", "build an agent framework", section="goals"
        )
        orchestrator1 = Orchestrator()
        orchestrator1.register(
            Agent(
                name="agent-1",
                registry=build_default_registry(),
                memory=memory1,
                profile=profile1,
                llm_provider=MockProvider(SESSION1_PLAN),
            )
        )
        result1 = orchestrator1.run(
            "agent-1", "echo hello superintelligence labs and remember my goal"
        )
        _print_result(result1)
        print(f"profile : {profile1.get_profile()}")
        memory1.close()

        print()
        print("=== Session 2: new objects, same DB — cross-session recall ===")
        memory2 = EpisodicMemory(db_path)
        profile2 = ProfileStore(profile_path)
        print(f"profile : {profile2.get_profile()}")
        hits = memory2.semantic_recall("hello greeting labs goal", top_k=3)
        for hit in hits:
            print(
                f"recall  : {hit['task']} -> {hit['result']} "
                f"(score {hit['score']:.3f})"
            )
        agent2 = Agent(
            name="agent-1",
            registry=build_default_registry(),
            memory=memory2,
            profile=profile2,
            llm_provider=MockProvider(),
        )
        result2 = agent2.run("echo hello again labs")
        _print_result(result2)
        memory2.close()

        ok = (
            result1.success
            and result2.success
            and profile2.get("goal") == "build an agent framework"
            and bool(hits)
            and "build an agent framework" in result2.steps[0].detail
        )
        print()
        print(f"cross-session memory: {'OK' if ok else 'FAILED'}")
        return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
