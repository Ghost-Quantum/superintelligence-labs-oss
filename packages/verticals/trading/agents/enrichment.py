"""Enrichment adapter: security evidence DexScreener cannot provide.

RugCheck-style read-only report client (generic field mapping,
injectable transport for offline tests). Fills, when the source
actually provides them:

- top10_holder_pct / top_holder_pct (from holder list)
- mint_authority_revoked / freeze_authority_revoked
  (explicit null/renounced only; a missing key stays unknown)
- honeypot (explicit flag, sellability, or named risk)
- safety score -> candidate score, when provided as 0..100

No env key / any failure -> candidate returned unchanged, fields
stay unknown, Auditor keeps vetoing. Enrichment never invents
evidence and never signs anything.
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable

DEFAULT_BASE_URL = "https://api.rugcheck.xyz/v1"
TIMEOUT_SECONDS = 10.0
MAX_RETRIES = 2

Transport = Callable[[str, float, dict[str, str]], tuple[int, Any]]


class EnrichmentError(RuntimeError):
    pass


def _urllib_transport(
    url: str, timeout: float, headers: dict[str, str]
) -> tuple[int, Any]:
    request = urllib.request.Request(
        url,
        headers={"Accept": "application/json", "User-Agent": "superintelligence-labs/0.1", **headers},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return exc.code, None


def _authority_revoked(report: dict[str, Any], *keys: str) -> bool | None:
    for key in keys:
        if key not in report:
            continue
        value = report[key]
        if value is None or value == "" or value is False:
            return True
        if isinstance(value, str) and value.lower() in {"renounced", "revoked", "none"}:
            return True
        return False  # an authority address/value is present
    return None


def _holder_pcts(report: dict[str, Any]) -> list[float]:
    holders = report.get("topHolders") or report.get("top_holders") or []
    pcts: list[float] = []
    if isinstance(holders, list):
        for holder in holders:
            if isinstance(holder, dict):
                raw = holder.get("pct", holder.get("percent", holder.get("percentage")))
            else:
                raw = holder
            try:
                pcts.append(float(raw))
            except (TypeError, ValueError):
                continue
    return sorted(pcts, reverse=True)


def _honeypot(report: dict[str, Any]) -> bool | None:
    if isinstance(report.get("honeypot"), bool):
        return report["honeypot"]
    if isinstance(report.get("isHoneypot"), bool):
        return report["isHoneypot"]
    sellable = report.get("sellable", report.get("canSell"))
    if isinstance(sellable, bool):
        return not sellable
    risks = report.get("risks")
    if isinstance(risks, list):
        for risk in risks:
            name = ""
            if isinstance(risk, dict):
                name = str(risk.get("name") or risk.get("description") or "")
            elif isinstance(risk, str):
                name = risk
            if "honeypot" in name.lower():
                return True
        return False  # a risks list was provided and none is honeypot
    return None


def apply_enrichment(
    candidate: dict[str, Any], report: dict[str, Any]
) -> dict[str, Any]:
    """Merge proven evidence into a candidate dict (copy)."""
    enriched = dict(candidate)
    pcts = _holder_pcts(report)
    if pcts:
        enriched["top_holder_pct"] = pcts[0]
        enriched["top10_holder_pct"] = round(sum(pcts[:10]), 6)
    mint_revoked = _authority_revoked(
        report, "mintAuthority", "mint_authority", "mintAuthorityRenounced"
    )
    if mint_revoked is not None:
        enriched["mint_authority_revoked"] = mint_revoked
    freeze_revoked = _authority_revoked(
        report, "freezeAuthority", "freeze_authority", "freezeAuthorityRenounced"
    )
    if freeze_revoked is not None:
        enriched["freeze_authority_revoked"] = freeze_revoked
    honeypot = _honeypot(report)
    if honeypot is not None:
        enriched["honeypot"] = honeypot
    for key in ("safety_score", "safetyScore", "score_normalised", "scoreNormalised"):
        raw = report.get(key)
        if isinstance(raw, (int, float)) and not isinstance(raw, bool):
            if 0 <= float(raw) <= 100:
                enriched["score"] = float(raw)
            break
    enriched["enriched"] = True
    return enriched


class EnrichmentAdapter:
    """Read-only token report client. API key (if the provider
    needs one) comes from ENRICHMENT_API_KEY env and is sent as a
    header only — never logged, never required for tests."""

    def __init__(
        self,
        transport: Transport | None = None,
        timeout: float = TIMEOUT_SECONDS,
        max_retries: int = MAX_RETRIES,
        base_url: str | None = None,
        api_key: str | None = None,
    ) -> None:
        self.transport = transport or _urllib_transport
        self.timeout = timeout
        self.max_retries = max(0, min(max_retries, MAX_RETRIES))
        self.base_url = (
            base_url or os.environ.get("ENRICHMENT_BASE_URL") or DEFAULT_BASE_URL
        ).rstrip("/")
        self._api_key = api_key if api_key is not None else os.environ.get(
            "ENRICHMENT_API_KEY", ""
        )

    def fetch_report(self, mint: str) -> dict[str, Any]:
        url = f"{self.base_url}/tokens/{urllib.parse.quote(mint, safe='')}/report/summary"
        headers = {}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        last_error: Exception | None = None
        for _ in range(self.max_retries + 1):
            try:
                status, payload = self.transport(url, self.timeout, headers)
            except Exception as exc:
                last_error = exc
                continue
            if status == 200 and isinstance(payload, dict):
                return payload
            if 500 <= status < 600:
                last_error = EnrichmentError(f"HTTP {status}")
                continue
            raise EnrichmentError(f"enrichment HTTP {status}")
        raise EnrichmentError(f"enrichment unreachable: {last_error}")

    def enrich(self, candidate: dict[str, Any]) -> dict[str, Any]:
        """Enriched copy, or the original unchanged on any failure."""
        try:
            report = self.fetch_report(str(candidate.get("mint") or ""))
        except Exception:
            return candidate
        return apply_enrichment(candidate, report)
