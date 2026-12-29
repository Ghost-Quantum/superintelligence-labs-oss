"""SDK demo: two sessions through SuperIntelligenceLab.

Session 1 saves a profile fact and runs a multi-step MockProvider
plan with LLM-synthesized answer. Session 2 is a brand-new client
on the same base_dir: profile and episodic recall survive.

    python3 -m examples.sdk_demo
"""
from __future__ import annotations

import tempfile
from pathlib import Path

from packages.core import MockProvider
from packages.sdk import SuperIntelligenceLab

SESSION1_RESPONSES = [
    {
        "steps": [
            {
                "action": "Echo the greeting",
                "tool": "echo",
                "args": {"text": "hello superintelligence labs"},
                "reason": "greet and prove the tool path",
            },
            {
                "action": "Confirm the profile fact was saved",
                "tool": None,
                "args": {},
                "reason": "summarize the multi-step run",
            },
        ]
    },
    "Hello! Greeting echoed and your goal is saved in my profile.",
]


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="superintelligence-labs-sdk-") as tmp:
        base_dir = Path(tmp) / "lab"

        print("=== Session 1: SDK run with MockProvider plan + synthesis ===")
        lab1 = SuperIntelligenceLab(
            base_dir=base_dir, provider=MockProvider(SESSION1_RESPONSES)
        )
        lab1.remember("operator", "labs operator")
        lab1.remember("goal", "build an agent framework", section="goals")
        result1 = lab1.run("echo hello superintelligence labs and remember my goal")
        print(f"run     : {result1}")
        print(f"profile : {lab1.profile()}")
        lab1.close()

        print()
        print("=== Session 2: new SDK client, same base_dir ===")
        lab2 = SuperIntelligenceLab(base_dir=base_dir, provider=MockProvider())
        print(f"profile : {lab2.profile()}")
        hits = lab2.recall("hello greeting labs goal", top_k=3)
        for hit in hits:
            print(f"recall  : {hit['task']} -> {hit['result']} (score {hit['score']:.3f})")
        result2 = lab2.run("echo hello again labs")
        print(f"run     : {result2}")
        lab2.close()

        ok = (
            result1["success"]
            and result1["plan_source"] == "llm"
            and result1["answer_source"] == "llm"
            and result2["success"]
            and bool(hits)
            and lab2.profile()["goals"].get("goal") == "build an agent framework"
        )
        print()
        print(f"cross-session SDK memory: {'OK' if ok else 'FAILED'}")
        return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
