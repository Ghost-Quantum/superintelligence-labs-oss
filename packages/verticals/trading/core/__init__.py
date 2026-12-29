"""Trading core: orchestrator, risk policy, paper ledger.

``TradingOrchestrator`` is loaded lazily: agents import
``core.policy``, and an eager orchestrator import here would be
circular (orchestrator imports the agents).
"""
from typing import Any

from packages.verticals.trading.core.paper import PaperLedger
from packages.verticals.trading.core.policy import KillSwitch, RiskPolicy

__all__ = ["KillSwitch", "PaperLedger", "RiskPolicy", "TradingOrchestrator"]


def __getattr__(name: str) -> Any:
    if name == "TradingOrchestrator":
        from packages.verticals.trading.core.orchestrator import (
            TradingOrchestrator,
        )

        return TradingOrchestrator
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
