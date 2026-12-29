"""Two agents transact in the lab (paper credits only).

Provider lists a service, buyer quotes, escrow holds the credits,
provider delivers evidence, buyer accepts, escrow releases minus
platform fee, reputation updates, audit chain verifies.
"""
from __future__ import annotations

import tempfile
from pathlib import Path

from packages.sdk import SuperIntelligenceLab


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        lab = SuperIntelligenceLab(base_dir=Path(tmp))
        provider = lab.commerce_register_agent(
            "scout-agent", "ghost-corp", ["token-scan", "risk-report"]
        )
        buyer = lab.commerce_register_agent(
            "buyer-agent", "external-lab", ["portfolio"]
        )
        print(f"provider: {provider['agent_id']} fp={provider['fingerprint']}")
        print(f"buyer   : {buyer['agent_id']} fp={buyer['fingerprint']}")
        lab.commerce_grant_paper_credits(buyer["agent_id"], 100)
        service = lab.commerce_list_service(
            provider["agent_id"],
            "token risk report",
            "18-check fail-closed risk report for one mint",
            price_credits=25,
        )
        print(f"service : {service['service_id']} price=25 paper credits")
        invoice = lab.commerce_quote(buyer["agent_id"], service["service_id"])
        print(f"quote   : {invoice['invoice_id']} amount={invoice['amount']}"
              f" fee={invoice['fee']} status={invoice['status']}")
        invoice = lab.commerce_fund_escrow(buyer["agent_id"], invoice["invoice_id"])
        print(f"escrow  : status={invoice['status']} "
              f"buyer={lab.commerce_balance(buyer['agent_id'])}")
        invoice = lab.commerce_deliver(
            provider["agent_id"], invoice["invoice_id"],
            "risk report: SAFE_MINT_1 approve, 18/18 checks, net edge 345bps",
        )
        print(f"delivered: evidence_digest={invoice['evidence_digest'][:16]}...")
        invoice = lab.commerce_accept(
            buyer["agent_id"], invoice["invoice_id"], rating=5
        )
        print(f"released: status={invoice['status']} rating={invoice['rating']}")
        print(f"provider balance: {lab.commerce_balance(provider['agent_id'])}")
        print(f"buyer balance   : {lab.commerce_balance(buyer['agent_id'])}")
        print(f"reputation      : {lab.commerce_reputation(provider['agent_id'])}")
        audit = lab.commerce_audit_verify()
        print(f"audit chain     : {audit}")
        lab.close()
        ok = audit["valid"] and invoice["status"] == "released"
        print("commerce demo (paper agent-to-agent):", "OK" if ok else "FAIL")
        return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
