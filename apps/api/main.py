"""FastAPI skeleton.

Importable with or without FastAPI installed: without it, ``app`` is
``None`` and the plain ``health()`` / ``run_task()`` functions still
work (that is what the tests exercise). With it::

    pip install -e ".[api]"
    uvicorn apps.api.main:app --reload
"""
from __future__ import annotations

from typing import Any

from packages.core import Agent, Orchestrator
from packages.memory import EpisodicMemory
from packages.tools import build_default_registry

_memory = EpisodicMemory(":memory:")
_orchestrator = Orchestrator()
_orchestrator.register(
    Agent(name="agent-1", registry=build_default_registry(), memory=_memory)
)


def health() -> dict[str, Any]:
    return {"status": "ok", "agents": _orchestrator.list_agents()}


def run_task(task: str, agent: str = "agent-1") -> dict[str, Any]:
    result = _orchestrator.run(agent, task)
    return {
        "agent": result.agent,
        "task": result.task,
        "output": result.output,
        "success": result.success,
        "phases": result.phases(),
    }


try:  # pragma: no cover - exercised only when fastapi is installed
    from fastapi import FastAPI
    from pydantic import BaseModel

    class RunRequest(BaseModel):
        task: str
        agent: str = "agent-1"

    app = FastAPI(title="Superintelligence Labs API", version="0.1.0")

    @app.get("/health")
    def _health() -> dict[str, Any]:
        return health()

    @app.post("/agents/run")
    def _run(request: RunRequest) -> dict[str, Any]:
        return run_task(request.task, agent=request.agent)

except ImportError:  # fastapi not installed: skeleton stays importable
    app = None
