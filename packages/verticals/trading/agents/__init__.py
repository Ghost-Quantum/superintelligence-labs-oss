"""Trading agents: Ghost (scan), Snake (edge), Orion (paper
execute), Auditor (fail-closed risk gate)."""
from packages.verticals.trading.agents.auditor import Auditor, Decision
from packages.verticals.trading.agents.dexscreener import DexScreenerAdapter
from packages.verticals.trading.agents.enrichment import EnrichmentAdapter
from packages.verticals.trading.agents.ghost import GhostScanner, TokenCandidate
from packages.verticals.trading.agents.orion import OrionPaperExecutor, PaperOrder
from packages.verticals.trading.agents.snake import EdgeResult, Snake

__all__ = [
    "Auditor",
    "Decision",
    "DexScreenerAdapter",
    "EnrichmentAdapter",
    "EdgeResult",
    "GhostScanner",
    "OrionPaperExecutor",
    "PaperOrder",
    "Snake",
    "TokenCandidate",
]
