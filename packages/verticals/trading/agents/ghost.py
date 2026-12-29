"""Ghost: token scanner over a mock data source.

The data source is the seam for a real API later: pass any callable
returning a list of token dicts, a path to a JSON file shaped like
``data/mock_tokens.json``, or a plain list of dicts. Corrupt or
missing data yields zero candidates — downstream, the Auditor
vetoes unknown mints (fail-closed).
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Callable

_DEFAULT_DATA = Path(__file__).resolve().parent.parent / "data" / "mock_tokens.json"


def _opt_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def evidence_digest(candidates: list[dict[str, Any]]) -> str:
    """Stable SHA-256 over canonical candidate dicts. Snake/Auditor
    can recompute it to detect tampered scan evidence."""
    canonical = json.dumps(candidates, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


@dataclass
class TokenCandidate:
    mint: str
    symbol: str
    name: str
    risk_level: str  # SAFE | WARNING | DANGER
    score: float  # 0..100, higher is safer
    price_sol: float
    liquidity_sol: float
    volume_24h_sol: float = 0.0
    holders: int = 0
    mint_authority_revoked: bool = False
    freeze_authority_revoked: bool = False
    top_holder_pct: float = 100.0
    expected_edge_bps: float = 0.0
    fee_bps: float = 0.0  # per leg; Snake charges both legs
    slippage_bps: float = 0.0
    # Evidence fields: None means unknown, and unknown is a veto.
    age_seconds: float | None = None
    honeypot: bool | None = None
    top10_holder_pct: float | None = None
    quote_age_ms: float | None = None
    snapshots: int | None = None
    buy_price_sol: float | None = None
    sell_price_sol: float | None = None
    source: str = "mock"  # mock | dexscreener | fallback
    enriched: bool = False

    @property
    def risk_pre_score(self) -> float:
        return self.score

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["risk_pre_score"] = self.risk_pre_score
        return data

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "TokenCandidate | None":
        try:
            candidate = cls(
                mint=str(raw["mint"]),
                symbol=str(raw.get("symbol", "")),
                name=str(raw.get("name", "")),
                risk_level=str(raw.get("risk_level", "DANGER")).upper(),
                score=float(raw.get("score", 0)),
                price_sol=float(raw.get("price_sol", 0)),
                liquidity_sol=float(raw.get("liquidity_sol", 0)),
                volume_24h_sol=float(raw.get("volume_24h_sol", 0)),
                holders=int(raw.get("holders", 0)),
                mint_authority_revoked=bool(raw.get("mint_authority_revoked", False)),
                freeze_authority_revoked=bool(
                    raw.get("freeze_authority_revoked", False)
                ),
                top_holder_pct=float(raw.get("top_holder_pct", 100)),
                expected_edge_bps=float(raw.get("expected_edge_bps", 0)),
                fee_bps=float(raw.get("fee_bps", 0)),
                slippage_bps=float(raw.get("slippage_bps", 0)),
                age_seconds=_opt_float(raw.get("age_seconds")),
                honeypot=(
                    raw["honeypot"] if isinstance(raw.get("honeypot"), bool) else None
                ),
                top10_holder_pct=_opt_float(raw.get("top10_holder_pct")),
                quote_age_ms=_opt_float(raw.get("quote_age_ms")),
                snapshots=(
                    int(raw["snapshots"])
                    if isinstance(raw.get("snapshots"), (int, float))
                    and not isinstance(raw.get("snapshots"), bool)
                    else None
                ),
                buy_price_sol=_opt_float(raw.get("buy_price_sol")),
                sell_price_sol=_opt_float(raw.get("sell_price_sol")),
                source=str(raw.get("source") or "mock"),
                enriched=bool(raw.get("enriched")),
            )
        except (KeyError, TypeError, ValueError):
            return None
        if not candidate.mint or candidate.price_sol <= 0:
            return None
        if candidate.risk_level not in ("SAFE", "WARNING", "DANGER"):
            candidate.risk_level = "DANGER"  # unknown label: fail closed
        return candidate


class GhostScanner:
    """Mock by default. ``adapter="http"`` reads DexScreener
    (read-only); any adapter failure falls back to mock candidates
    re-marked source="fallback" so downstream never mistakes stale
    mock data for live data."""

    def __init__(
        self,
        data_source: (
            str | Path | list[dict[str, Any]] | Callable[[], list[dict[str, Any]]] | None
        ) = None,
        adapter: str | Any = "mock",
        http_transport: Any = None,
        enrichment: str | Any = None,
        enrichment_transport: Any = None,
    ) -> None:
        self._data_source = data_source
        if adapter == "http":
            from packages.verticals.trading.agents.dexscreener import (
                DexScreenerAdapter,
            )

            self._adapter: Any = DexScreenerAdapter(transport=http_transport)
        elif adapter in (None, "mock"):
            self._adapter = None
        else:
            self._adapter = adapter  # injected adapter object (tests)
        if enrichment == "rugcheck":
            from packages.verticals.trading.agents.enrichment import (
                EnrichmentAdapter,
            )

            self._enrichment: Any = EnrichmentAdapter(
                transport=enrichment_transport
            )
        else:
            self._enrichment = enrichment  # None or injected object

    def _load_raw(self) -> list[dict[str, Any]]:
        source = self._data_source
        try:
            if source is None:
                data = json.loads(_DEFAULT_DATA.read_text(encoding="utf-8"))
            elif callable(source):
                data = source()
            elif isinstance(source, list):
                data = source
            else:
                data = json.loads(Path(source).read_text(encoding="utf-8"))
        except Exception:
            return []  # fail closed: no data, no candidates
        if isinstance(data, dict):
            data = data.get("tokens", [])
        return data if isinstance(data, list) else []

    def candidates(self) -> list[TokenCandidate]:
        found = []
        for raw in self._load_raw():
            if isinstance(raw, dict):
                candidate = TokenCandidate.from_dict(raw)
                if candidate is not None:
                    found.append(candidate)
        return sorted(found, key=lambda c: -c.score)

    def _fallback_scan(self, query: str) -> list[TokenCandidate]:
        found = self._mock_scan(query)
        for candidate in found:
            candidate.source = "fallback"
        return found

    def _mock_scan(self, query: str = "") -> list[TokenCandidate]:
        query = (query or "").strip().lower()
        all_candidates = self.candidates()
        if not query:
            return all_candidates
        return [
            c
            for c in all_candidates
            if query in c.mint.lower()
            or query in c.symbol.lower()
            or query in c.name.lower()
        ]

    def scan(self, query: str = "") -> list[TokenCandidate]:
        """Candidates matching ``query``, safest first. With the http
        adapter, live DexScreener results; on any failure, mock
        candidates marked source="fallback"."""
        if self._adapter is not None:
            try:
                raw_list = self._adapter.fetch(query)
            except Exception:
                return self._fallback_scan(query)
            found = []
            for raw in raw_list:
                if isinstance(raw, dict):
                    if self._enrichment is not None:
                        raw = self._enrichment.enrich(raw)
                    candidate = TokenCandidate.from_dict(raw)
                    if candidate is not None:
                        found.append(candidate)
            return found
        return self._mock_scan(query)

    def get(self, mint: str) -> TokenCandidate | None:
        if self._adapter is not None:
            for candidate in self.scan(mint):
                if candidate.mint == mint:
                    return candidate
            # Fallback scan may not contain the mint; unknown = None.
            return None
        for candidate in self.candidates():
            if candidate.mint == mint:
                return candidate
        return None

    def scan_with_digest(
        self, query: str = ""
    ) -> tuple[list[TokenCandidate], str]:
        found = self.scan(query)
        return found, evidence_digest([c.to_dict() for c in found])
