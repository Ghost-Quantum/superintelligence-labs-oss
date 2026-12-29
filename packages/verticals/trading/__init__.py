"""Trading vertical (paper-only): Ghost -> Snake -> Orion -> Auditor.

Mock data source, deterministic offline logic, fail-closed risk
gate. No live trading, no signing, no keys anywhere in this package.
"""
from packages.verticals.trading.agents import (
    Auditor,
    GhostScanner,
    OrionPaperExecutor,
    Snake,
)
from packages.verticals.trading.core import (
    KillSwitch,
    PaperLedger,
    RiskPolicy,
    TradingOrchestrator,
)

__all__ = [
    "Auditor",
    "GhostScanner",
    "KillSwitch",
    "OrionPaperExecutor",
    "PaperLedger",
    "RiskPolicy",
    "Snake",
    "TradingOrchestrator",
]
