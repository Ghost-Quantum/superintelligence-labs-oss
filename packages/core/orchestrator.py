"""Orchestrator: a named registry of agents plus task routing."""
from __future__ import annotations

from packages.core.agent import Agent, AgentResult


class Orchestrator:
    def __init__(self) -> None:
        self._agents: dict[str, Agent] = {}

    def register(self, agent: Agent) -> Agent:
        if agent.name in self._agents:
            raise ValueError(f"agent already registered: {agent.name!r}")
        self._agents[agent.name] = agent
        return agent

    def get(self, name: str) -> Agent:
        try:
            return self._agents[name]
        except KeyError:
            known = ", ".join(sorted(self._agents)) or "(none)"
            raise KeyError(f"unknown agent {name!r}; registered: {known}") from None

    def list_agents(self) -> list[str]:
        return sorted(self._agents)

    def run(self, agent_name: str, task: str) -> AgentResult:
        return self.get(agent_name).run(task)

    def run_first(self, task: str) -> AgentResult:
        """Run ``task`` on the first registered agent (demo convenience)."""
        if not self._agents:
            raise ValueError("no agents registered")
        return next(iter(self._agents.values())).run(task)
