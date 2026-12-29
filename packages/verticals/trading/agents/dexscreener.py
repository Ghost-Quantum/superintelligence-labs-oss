"""DexScreener read-only HTTP adapter for Ghost.

Public API only, GET only: no signing, no wallet, no keys.
Timeout 10s, at most 2 retries (network errors and HTTP 5xx only).
Any failure raises DexScreenerError; GhostScanner falls back to
mock data and marks candidates source="fallback".

Honesty boundary: DexScreener does not provide honeypot status,
holder concentration, or mint/freeze authority. Those fields stay
unknown (None/False), so the Auditor vetoes http candidates until
an enrichment source proves them. Discovery is not approval.
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable

BASE_URL = "https://api.dexscreener.com/latest/dex"
TIMEOUT_SECONDS = 10.0
MAX_RETRIES = 2

# transport(url, timeout) -> (status, parsed_json); injectable for tests
Transport = Callable[[str, float], tuple[int, Any]]


class DexScreenerError(RuntimeError):
    """Adapter failure; caller falls back to mock."""


def _urllib_transport(url: str, timeout: float) -> tuple[int, Any]:
    request = urllib.request.Request(
        url, headers={"Accept": "application/json", "User-Agent": "superintelligence-labs/0.1"}
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return exc.code, None


def pair_to_candidate(pair: dict[str, Any], now_ms: float | None = None) -> dict[str, Any] | None:
    """Map one DexScreener pair to a candidate dict, or None if the
    pair lacks a usable mint/price. Unknown evidence stays unknown."""
    base = pair.get("baseToken") or {}
    quote = pair.get("quoteToken") or {}
    mint = str(base.get("address") or "").strip()
    try:
        price_native = float(pair.get("priceNative") or 0)
    except (TypeError, ValueError):
        return None
    if not mint or price_native <= 0:
        return None
    quote_symbol = str(quote.get("symbol") or "").upper()
    if quote_symbol not in {"SOL", "WSOL"}:
        # priceNative is denominated in the quote token; a USDC/WETH
        # quote is not a SOL price. Cross-chain wrapped-SOL pairs
        # from search are not Solana candidates.
        return None
    liquidity = pair.get("liquidity") or {}
    # Bonding-curve pairs (e.g. pump.fun) report liquidity=null:
    # that is unknown depth, recorded as 0 so the gate vetoes.
    liquidity_sol = 0.0
    try:
        liquidity_sol = float(liquidity.get("quote") or 0)
    except (TypeError, ValueError):
        liquidity_sol = 0.0
    volume = pair.get("volume") or {}
    try:
        volume_24h = float(volume.get("h24") or 0)
    except (TypeError, ValueError):
        volume_24h = 0.0
    age_seconds: float | None = None
    created_ms = pair.get("pairCreatedAt")
    if isinstance(created_ms, (int, float)) and created_ms > 0:
        current_ms = now_ms if now_ms is not None else time.time() * 1000
        age_seconds = max(0.0, (current_ms - float(created_ms)) / 1000.0)
    return {
        "mint": mint,
        "symbol": str(base.get("symbol") or ""),
        "name": str(base.get("name") or ""),
        # No safety evidence from this source: WARNING at best,
        # score 0 until enrichment proves otherwise.
        "risk_level": "WARNING",
        "score": 0,
        "price_sol": price_native,
        "liquidity_sol": liquidity_sol,
        "volume_24h": volume_24h,
        "holders": 0,
        "mint_authority_revoked": False,
        "freeze_authority_revoked": False,
        "top_holder_pct": 100,
        "expected_edge_bps": 0,
        "fee_bps": 25,
        "slippage_bps": 0,
        "age_seconds": age_seconds,
        "honeypot": None,
        "top10_holder_pct": None,
        "quote_age_ms": 0,
        "snapshots": 1,
        "source": "dexscreener",
    }


class DexScreenerAdapter:
    """Read-only search/tokens client with bounded retries."""

    def __init__(
        self,
        transport: Transport | None = None,
        timeout: float = TIMEOUT_SECONDS,
        max_retries: int = MAX_RETRIES,
        base_url: str = BASE_URL,
    ) -> None:
        self.transport = transport or _urllib_transport
        self.timeout = timeout
        self.max_retries = max(0, min(max_retries, MAX_RETRIES))
        self.base_url = base_url.rstrip("/")

    def _get_json(self, url: str) -> Any:
        last_error: Exception | None = None
        for attempt in range(self.max_retries + 1):
            try:
                status, payload = self.transport(url, self.timeout)
            except Exception as exc:  # network/timeout: retryable
                last_error = exc
                continue
            if status == 200 and isinstance(payload, dict):
                return payload
            if 500 <= status < 600:
                last_error = DexScreenerError(f"HTTP {status}")
                continue
            raise DexScreenerError(f"DexScreener HTTP {status} for {url}")
        raise DexScreenerError(
            f"DexScreener unreachable after {self.max_retries + 1} attempts: {last_error}"
        )

    def _pairs_to_candidates(self, payload: dict[str, Any]) -> list[dict[str, Any]]:
        pairs = payload.get("pairs")
        if not isinstance(pairs, list):
            raise DexScreenerError("DexScreener response missing pairs list")
        best: dict[str, dict[str, Any]] = {}
        for pair in pairs:
            if not isinstance(pair, dict):
                continue
            candidate = pair_to_candidate(pair)
            if candidate is None:
                continue
            existing = best.get(candidate["mint"])
            if existing is None or candidate["liquidity_sol"] > existing["liquidity_sol"]:
                best[candidate["mint"]] = candidate
        return sorted(
            best.values(), key=lambda c: c["liquidity_sol"], reverse=True
        )

    def search(self, query: str) -> list[dict[str, Any]]:
        url = f"{self.base_url}/search?q={urllib.parse.quote(query)}"
        return self._pairs_to_candidates(self._get_json(url))

    def tokens(self, mint: str) -> list[dict[str, Any]]:
        url = f"{self.base_url}/tokens/{urllib.parse.quote(mint, safe='')}"
        return self._pairs_to_candidates(self._get_json(url))

    def fetch_price_sol(self, mint: str) -> float:
        """Live SOL price for a mint from its deepest SOL pair.
        Raises DexScreenerError when no usable price exists."""
        candidates = self.tokens(mint)
        for candidate in candidates:
            price = candidate.get("price_sol") or 0
            if price > 0:
                return float(price)
        raise DexScreenerError(f"no live SOL price for {mint}")

    def fetch(self, query: str) -> list[dict[str, Any]]:
        """Address-like query -> tokens endpoint; else search."""
        text = (query or "").strip()
        if len(text) >= 32 and " " not in text:
            return self.tokens(text)
        return self.search(text or "SOL")
