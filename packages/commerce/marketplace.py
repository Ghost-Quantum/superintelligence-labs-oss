"""Agent commerce layer — paper credits only.

Agents register an identity, list paid services/tools, quote each
other, hold payment in escrow, deliver evidence, and settle on
acceptance. Every step is recorded in a hash-chained audit trail;
reputation is derived from settled invoices, never self-claimed.

Hard boundaries: paper credits only. No signing, no wallet, no
real money, no live transaction. A future live rail would sit
behind the same quote/escrow/evidence interface and a separate
explicit approval gate.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from packages.core.safety import redact

PLATFORM_ACCOUNT = "platform"
ALLOWED_RISK_LEVELS = ("SAFE", "WARNING")  # DANGER services cannot list


class CommerceError(RuntimeError):
    pass


def _digest(payload: Any) -> str:
    canonical = json.dumps(payload, sort_keys=True, default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


@dataclass
class AgentIdentity:
    agent_id: str
    name: str
    owner: str
    capabilities: list[str] = field(default_factory=list)
    created_at: float = 0.0

    @property
    def fingerprint(self) -> str:
        return _digest(
            {
                "agent_id": self.agent_id,
                "name": self.name,
                "owner": self.owner,
                "capabilities": sorted(self.capabilities),
            }
        )[:16]


@dataclass
class ServiceListing:
    service_id: str
    provider_id: str
    name: str
    description: str
    price_credits: float
    risk_level: str = "SAFE"
    active: bool = True


class Marketplace:
    """SQLite-backed paper marketplace for agent-to-agent services."""

    def __init__(
        self,
        db_path: str | Path = ":memory:",
        fee_bps: float = 100.0,
        max_ticket_credits: float = 1000.0,
        rate_limit_quotes: int = 20,
        rate_window_seconds: float = 60.0,
    ) -> None:
        if fee_bps < 0 or fee_bps >= 10000:
            raise ValueError("fee_bps must be in [0, 10000)")
        if max_ticket_credits <= 0:
            raise ValueError("max_ticket_credits must be positive")
        self.fee_bps = fee_bps
        self.max_ticket_credits = max_ticket_credits
        self.rate_limit_quotes = rate_limit_quotes
        self.rate_window_seconds = rate_window_seconds
        self._conn = sqlite3.connect(str(db_path))
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS agents (
                agent_id TEXT PRIMARY KEY, name TEXT, owner TEXT,
                capabilities TEXT, created_at REAL
            );
            CREATE TABLE IF NOT EXISTS accounts (
                agent_id TEXT PRIMARY KEY,
                balance REAL NOT NULL DEFAULT 0,
                held REAL NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS services (
                service_id TEXT PRIMARY KEY, provider_id TEXT,
                name TEXT, description TEXT, price_credits REAL,
                risk_level TEXT, active INTEGER DEFAULT 1
            );
            CREATE TABLE IF NOT EXISTS invoices (
                invoice_id TEXT PRIMARY KEY, service_id TEXT,
                buyer_id TEXT, provider_id TEXT, amount REAL,
                fee REAL, status TEXT, evidence_digest TEXT,
                evidence_summary TEXT, rating INTEGER,
                created_at REAL, updated_at REAL
            );
            CREATE TABLE IF NOT EXISTS audit_events (
                seq INTEGER PRIMARY KEY AUTOINCREMENT,
                ts REAL, event TEXT, actor TEXT, subject TEXT,
                detail TEXT, prev_hash TEXT, hash TEXT
            );
            CREATE TABLE IF NOT EXISTS rate_events (
                agent_id TEXT, ts REAL
            );
            """
        )
        self._conn.execute(
            "INSERT OR IGNORE INTO accounts (agent_id) VALUES (?)",
            (PLATFORM_ACCOUNT,),
        )
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()

    # -- audit ------------------------------------------------------
    def _audit(self, event: str, actor: str, subject: str, detail: str) -> None:
        row = self._conn.execute(
            "SELECT hash FROM audit_events ORDER BY seq DESC LIMIT 1"
        ).fetchone()
        prev_hash = row["hash"] if row else "GENESIS"
        ts = time.time()
        payload = {
            "ts": ts, "event": event, "actor": actor,
            "subject": subject, "detail": redact(detail),
            "prev_hash": prev_hash,
        }
        self._conn.execute(
            "INSERT INTO audit_events (ts,event,actor,subject,detail,prev_hash,hash)"
            " VALUES (?,?,?,?,?,?,?)",
            (ts, event, actor, subject, payload["detail"], prev_hash, _digest(payload)),
        )
        self._conn.commit()

    def audit_verify(self) -> dict[str, Any]:
        rows = self._conn.execute(
            "SELECT * FROM audit_events ORDER BY seq"
        ).fetchall()
        prev_hash = "GENESIS"
        for row in rows:
            payload = {
                "ts": row["ts"], "event": row["event"],
                "actor": row["actor"], "subject": row["subject"],
                "detail": row["detail"], "prev_hash": row["prev_hash"],
            }
            if row["prev_hash"] != prev_hash or _digest(payload) != row["hash"]:
                return {"valid": False, "events": len(rows), "broken_at": row["seq"]}
            prev_hash = row["hash"]
        return {"valid": True, "events": len(rows), "broken_at": None}

    # -- identity ---------------------------------------------------
    def register_agent(
        self, name: str, owner: str, capabilities: list[str] | None = None
    ) -> dict[str, Any]:
        if not name.strip() or not owner.strip():
            raise CommerceError("agent name and owner are required")
        identity = AgentIdentity(
            agent_id=f"agent-{uuid.uuid4().hex[:12]}",
            name=name.strip(),
            owner=owner.strip(),
            capabilities=list(capabilities or []),
            created_at=time.time(),
        )
        self._conn.execute(
            "INSERT INTO agents VALUES (?,?,?,?,?)",
            (
                identity.agent_id, identity.name, identity.owner,
                json.dumps(identity.capabilities), identity.created_at,
            ),
        )
        self._conn.execute(
            "INSERT INTO accounts (agent_id) VALUES (?)", (identity.agent_id,)
        )
        self._conn.commit()
        self._audit("agent_registered", identity.agent_id, identity.agent_id,
                    f"name={identity.name}")
        result = asdict(identity)
        result["fingerprint"] = identity.fingerprint
        return result

    def _require_agent(self, agent_id: str) -> None:
        row = self._conn.execute(
            "SELECT 1 FROM agents WHERE agent_id=?", (agent_id,)
        ).fetchone()
        if row is None and agent_id != PLATFORM_ACCOUNT:
            raise CommerceError(f"unknown agent {agent_id}")

    # -- paper credits ----------------------------------------------
    def grant_paper_credits(self, agent_id: str, amount: float) -> dict[str, Any]:
        """Test/demo faucet. Paper credits have no monetary value."""
        self._require_agent(agent_id)
        if amount <= 0:
            raise CommerceError("grant amount must be positive")
        self._conn.execute(
            "UPDATE accounts SET balance=balance+? WHERE agent_id=?",
            (amount, agent_id),
        )
        self._conn.commit()
        self._audit("paper_grant", PLATFORM_ACCOUNT, agent_id, f"amount={amount}")
        return self.balance(agent_id)

    def balance(self, agent_id: str) -> dict[str, Any]:
        self._require_agent(agent_id)
        row = self._conn.execute(
            "SELECT balance, held FROM accounts WHERE agent_id=?", (agent_id,)
        ).fetchone()
        return {
            "agent_id": agent_id,
            "balance_credits": row["balance"],
            "held_credits": row["held"],
            "paper": True,
        }

    # -- catalog ------------------------------------------------------
    def list_service(
        self,
        provider_id: str,
        name: str,
        description: str,
        price_credits: float,
        risk_level: str = "SAFE",
    ) -> dict[str, Any]:
        self._require_agent(provider_id)
        if risk_level not in ALLOWED_RISK_LEVELS:
            raise CommerceError(
                f"risk_level {risk_level} cannot list (fail-closed)"
            )
        if price_credits <= 0:
            raise CommerceError("price_credits must be positive")
        if price_credits > self.max_ticket_credits:
            raise CommerceError("price exceeds max ticket")
        listing = ServiceListing(
            service_id=f"svc-{uuid.uuid4().hex[:12]}",
            provider_id=provider_id,
            name=name.strip(),
            description=redact(description.strip()),
            price_credits=float(price_credits),
            risk_level=risk_level,
        )
        self._conn.execute(
            "INSERT INTO services VALUES (?,?,?,?,?,?,1)",
            (
                listing.service_id, provider_id, listing.name,
                listing.description, listing.price_credits, risk_level,
            ),
        )
        self._conn.commit()
        self._audit("service_listed", provider_id, listing.service_id,
                    f"name={listing.name} price={listing.price_credits}")
        return asdict(listing)

    def catalog(self) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            "SELECT * FROM services WHERE active=1 ORDER BY name"
        ).fetchall()
        return [dict(row) | {"active": bool(row["active"])} for row in rows]

    # -- quote / escrow / settle --------------------------------------
    def _check_rate_limit(self, agent_id: str) -> None:
        cutoff = time.time() - self.rate_window_seconds
        row = self._conn.execute(
            "SELECT COUNT(*) AS n FROM rate_events WHERE agent_id=? AND ts>?",
            (agent_id, cutoff),
        ).fetchone()
        if row["n"] >= self.rate_limit_quotes:
            raise CommerceError("rate limit exceeded for quotes")
        self._conn.execute(
            "INSERT INTO rate_events VALUES (?,?)", (agent_id, time.time())
        )
        self._conn.commit()

    def quote(self, buyer_id: str, service_id: str) -> dict[str, Any]:
        self._require_agent(buyer_id)
        self._check_rate_limit(buyer_id)
        row = self._conn.execute(
            "SELECT * FROM services WHERE service_id=? AND active=1",
            (service_id,),
        ).fetchone()
        if row is None:
            raise CommerceError(f"unknown service {service_id}")
        if row["provider_id"] == buyer_id:
            raise CommerceError("agent cannot buy its own service")
        amount = float(row["price_credits"])
        fee = round(amount * self.fee_bps / 10000.0, 6)
        invoice_id = f"inv-{uuid.uuid4().hex[:12]}"
        now = time.time()
        self._conn.execute(
            "INSERT INTO invoices (invoice_id,service_id,buyer_id,provider_id,"
            "amount,fee,status,created_at,updated_at) VALUES (?,?,?,?,?,?,"
            "'quoted',?,?)",
            (invoice_id, service_id, buyer_id, row["provider_id"],
             amount, fee, now, now),
        )
        self._conn.commit()
        self._audit("quoted", buyer_id, invoice_id,
                    f"service={service_id} amount={amount} fee={fee}")
        return self.invoice(invoice_id)

    def invoice(self, invoice_id: str) -> dict[str, Any]:
        row = self._conn.execute(
            "SELECT * FROM invoices WHERE invoice_id=?", (invoice_id,)
        ).fetchone()
        if row is None:
            raise CommerceError(f"unknown invoice {invoice_id}")
        return dict(row) | {"paper": True}

    def _transition(
        self, invoice_id: str, actor: str, from_status: str, to_status: str
    ) -> sqlite3.Row:
        row = self._conn.execute(
            "SELECT * FROM invoices WHERE invoice_id=?", (invoice_id,)
        ).fetchone()
        if row is None:
            raise CommerceError(f"unknown invoice {invoice_id}")
        if row["status"] != from_status:
            raise CommerceError(
                f"invoice is {row['status']}, expected {from_status}"
            )
        self._conn.execute(
            "UPDATE invoices SET status=?, updated_at=? WHERE invoice_id=?",
            (to_status, time.time(), invoice_id),
        )
        self._conn.commit()
        self._audit(to_status, actor, invoice_id, f"from={from_status}")
        return row

    def fund_escrow(self, buyer_id: str, invoice_id: str) -> dict[str, Any]:
        row = self.invoice(invoice_id)
        if row["buyer_id"] != buyer_id:
            raise CommerceError("only the buyer can fund escrow")
        total = row["amount"] + row["fee"]
        account = self._conn.execute(
            "SELECT balance FROM accounts WHERE agent_id=?", (buyer_id,)
        ).fetchone()
        if account["balance"] < total:
            raise CommerceError("insufficient paper credits for escrow")
        self._transition(invoice_id, buyer_id, "quoted", "escrowed")
        self._conn.execute(
            "UPDATE accounts SET balance=balance-?, held=held+? WHERE agent_id=?",
            (total, total, buyer_id),
        )
        self._conn.commit()
        return self.invoice(invoice_id)

    def deliver(
        self, provider_id: str, invoice_id: str, evidence: str
    ) -> dict[str, Any]:
        row = self.invoice(invoice_id)
        if row["provider_id"] != provider_id:
            raise CommerceError("only the provider can deliver")
        if not evidence.strip():
            raise CommerceError("delivery evidence is required")
        self._transition(invoice_id, provider_id, "escrowed", "delivered")
        self._conn.execute(
            "UPDATE invoices SET evidence_digest=?, evidence_summary=?"
            " WHERE invoice_id=?",
            (_digest(evidence), redact(evidence.strip())[:200], invoice_id),
        )
        self._conn.commit()
        return self.invoice(invoice_id)

    def accept(
        self, buyer_id: str, invoice_id: str, rating: int | None = None
    ) -> dict[str, Any]:
        row = self.invoice(invoice_id)
        if row["buyer_id"] != buyer_id:
            raise CommerceError("only the buyer can accept delivery")
        if rating is not None and not (1 <= rating <= 5):
            raise CommerceError("rating must be 1..5")
        self._transition(invoice_id, buyer_id, "delivered", "released")
        total = row["amount"] + row["fee"]
        self._conn.execute(
            "UPDATE accounts SET held=held-? WHERE agent_id=?",
            (total, buyer_id),
        )
        self._conn.execute(
            "UPDATE accounts SET balance=balance+? WHERE agent_id=?",
            (row["amount"], row["provider_id"]),
        )
        self._conn.execute(
            "UPDATE accounts SET balance=balance+? WHERE agent_id=?",
            (row["fee"], PLATFORM_ACCOUNT),
        )
        if rating is not None:
            self._conn.execute(
                "UPDATE invoices SET rating=? WHERE invoice_id=?",
                (rating, invoice_id),
            )
        self._conn.commit()
        return self.invoice(invoice_id)

    def dispute(self, buyer_id: str, invoice_id: str, reason: str) -> dict[str, Any]:
        row = self.invoice(invoice_id)
        if row["buyer_id"] != buyer_id:
            raise CommerceError("only the buyer can dispute")
        self._transition(invoice_id, buyer_id, "delivered", "disputed")
        self._audit("dispute_reason", buyer_id, invoice_id, reason[:200])
        return self.invoice(invoice_id)

    def refund(self, invoice_id: str) -> dict[str, Any]:
        """Operator resolution: return escrow to the buyer."""
        row = self.invoice(invoice_id)
        if row["status"] not in ("escrowed", "delivered", "disputed"):
            raise CommerceError(f"cannot refund invoice in {row['status']}")
        total = row["amount"] + row["fee"]
        self._transition(invoice_id, PLATFORM_ACCOUNT, row["status"], "refunded")
        self._conn.execute(
            "UPDATE accounts SET held=held-?, balance=balance+?"
            " WHERE agent_id=?",
            (total, total, row["buyer_id"]),
        )
        self._conn.commit()
        return self.invoice(invoice_id)

    # -- reputation -----------------------------------------------------
    def reputation(self, agent_id: str) -> dict[str, Any]:
        self._require_agent(agent_id)
        rows = self._conn.execute(
            "SELECT status, rating FROM invoices WHERE provider_id=?",
            (agent_id,),
        ).fetchall()
        released = [r for r in rows if r["status"] == "released"]
        refunded = [r for r in rows if r["status"] == "refunded"]
        ratings = [r["rating"] for r in released if r["rating"] is not None]
        return {
            "agent_id": agent_id,
            "completed": len(released),
            "refunded": len(refunded),
            "avg_rating": round(sum(ratings) / len(ratings), 3) if ratings else None,
            "evidence_backed": True,
        }
