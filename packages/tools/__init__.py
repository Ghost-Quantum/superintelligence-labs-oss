"""Tools: pluggable registry, sandboxed shell, built-in tools
(echo + trading vertical tools, all offline/deterministic)."""
from packages.tools.registry import (
    ToolRegistry,
    ToolSpec,
    default_registry,
    tool,
    trading_paper_execute,
    trading_risk_gate,
    trading_scan,
)
from packages.tools.shell import SandboxError, SandboxShell


@tool(description="Echo text back unchanged (dummy/demo tool)")
def echo(text: str) -> str:
    """Echo text back unchanged."""
    return text


def build_default_registry() -> ToolRegistry:
    """Fresh registry with the built-in tools (isolated per caller)."""
    registry = ToolRegistry()
    registry.register(echo, description="Echo text back unchanged (dummy/demo tool)")
    registry.register(
        trading_scan,
        description="Scan token candidates with risk pre-score (mock data, offline)",
    )
    registry.register(
        trading_risk_gate,
        description="Fail-closed trading risk gate: approve/veto with reasons",
    )
    registry.register(
        trading_paper_execute,
        description="Paper-execute a mint if the risk gate approves; returns receipt",
    )
    return registry


__all__ = [
    "SandboxError",
    "SandboxShell",
    "ToolRegistry",
    "ToolSpec",
    "build_default_registry",
    "default_registry",
    "echo",
    "tool",
    "trading_paper_execute",
    "trading_risk_gate",
    "trading_scan",
]
