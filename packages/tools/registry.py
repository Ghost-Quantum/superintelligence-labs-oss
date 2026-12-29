"""Pluggable tool registry with a ``@tool`` decorator.

Usage::

    registry = ToolRegistry()

    @registry.tool(description="Echo text back")
    def echo(text: str) -> str:
        return text

    registry.call("echo", text="hi")  # -> "hi"

A module-level ``default_registry`` plus a bare ``@tool`` decorator
are provided for quick scripts; tests and apps should prefer their
own ``ToolRegistry`` instance so state never leaks between runs.
"""
from __future__ import annotations

import inspect
from dataclasses import dataclass
from typing import Any, Callable


@dataclass
class ToolSpec:
    name: str
    description: str
    func: Callable[..., Any]

    def parameters(self) -> list[str]:
        return list(inspect.signature(self.func).parameters)


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, ToolSpec] = {}

    def register(
        self,
        func: Callable[..., Any],
        name: str | None = None,
        description: str = "",
    ) -> Callable[..., Any]:
        tool_name = name or func.__name__
        if tool_name in self._tools:
            raise ValueError(f"tool already registered: {tool_name!r}")
        self._tools[tool_name] = ToolSpec(
            name=tool_name,
            description=description or (func.__doc__ or "").strip().splitlines()[0]
            if (func.__doc__ or "").strip()
            else "",
            func=func,
        )
        return func

    def tool(
        self,
        name: str | None = None,
        description: str = "",
    ) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
        """Decorator form of :meth:`register`."""

        def decorator(func: Callable[..., Any]) -> Callable[..., Any]:
            return self.register(func, name=name, description=description)

        return decorator

    def get(self, name: str) -> ToolSpec:
        try:
            return self._tools[name]
        except KeyError:
            known = ", ".join(sorted(self._tools)) or "(none)"
            raise KeyError(f"unknown tool {name!r}; registered: {known}") from None

    def list_tools(self) -> list[str]:
        return sorted(self._tools)

    def describe(self) -> list[dict[str, Any]]:
        return [
            {
                "name": spec.name,
                "description": spec.description,
                "parameters": spec.parameters(),
            }
            for spec in (self._tools[name] for name in self.list_tools())
        ]

    def call(self, name: str, **kwargs: Any) -> Any:
        spec = self.get(name)
        # Bind first so a wrong argument fails with a clear TypeError
        # before the tool body runs.
        inspect.signature(spec.func).bind(**kwargs)
        return spec.func(**kwargs)

    def __contains__(self, name: str) -> bool:
        return name in self._tools

    def __len__(self) -> int:
        return len(self._tools)


default_registry = ToolRegistry()


def tool(
    name: str | None = None,
    description: str = "",
) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """Register a function on :data:`default_registry`."""
    return default_registry.tool(name=name, description=description)


# -- Trading vertical tools (Phase 4) -----------------------------------
# Deterministic and offline: mock token data, paper fills only,
# fail-closed risk gate. Imports are lazy so the registry module
# stays importable without the vertical.


def _trading_orchestrator() -> Any:
    from packages.verticals.trading import TradingOrchestrator

    return TradingOrchestrator()


@tool(description="Scan token candidates with risk pre-score (mock data, offline)")
def trading_scan(query_or_mint: str = "") -> list[dict[str, Any]]:
    """List token candidates matching a query/mint, safest first."""
    return _trading_orchestrator().scan(query_or_mint)


@tool(description="Fail-closed trading risk gate: approve/veto with reasons")
def trading_risk_gate(mint: str) -> dict[str, Any]:
    """Approve or veto a mint under the default risk policy."""
    return _trading_orchestrator().risk_gate(mint)


@tool(description="Paper-execute a mint if the risk gate approves; returns receipt")
def trading_paper_execute(mint: str, size: float) -> dict[str, Any]:
    """Paper fill only (in-memory ledger); veto means no fill."""
    return _trading_orchestrator().paper_trade(mint, size)
