"""Agent commerce: paper escrow flow, fail-closed guards, audit."""
import pytest

from packages.commerce import CommerceError, Marketplace
from packages.sdk import SuperIntelligenceLab


@pytest.fixture()
def market():
    m = Marketplace()
    yield m
    m.close()


@pytest.fixture()
def agents(market):
    provider = market.register_agent("scout", "ghost", ["scan"])
    buyer = market.register_agent("buyer", "ext", [])
    market.grant_paper_credits(buyer["agent_id"], 100)
    return provider, buyer


def _service(market, provider, price=25):
    return market.list_service(
        provider["agent_id"], "risk report", "18 checks", price
    )


def test_full_flow_releases_minus_fee(market, agents):
    provider, buyer = agents
    svc = _service(market, provider)
    inv = market.quote(buyer["agent_id"], svc["service_id"])
    assert inv["status"] == "quoted" and inv["fee"] == 0.25
    market.fund_escrow(buyer["agent_id"], inv["invoice_id"])
    assert market.balance(buyer["agent_id"])["held_credits"] == 25.25
    delivered = market.deliver(provider["agent_id"], inv["invoice_id"], "report")
    assert delivered["evidence_digest"]
    released = market.accept(buyer["agent_id"], inv["invoice_id"], rating=5)
    assert released["status"] == "released"
    assert market.balance(provider["agent_id"])["balance_credits"] == 25
    assert market.balance(buyer["agent_id"])["balance_credits"] == 74.75
    assert market.balance("platform")["balance_credits"] == 0.25


def test_identity_fingerprint_stable_and_unique(market):
    a = market.register_agent("a", "owner", ["x"])
    b = market.register_agent("b", "owner", ["x"])
    assert a["fingerprint"] != b["fingerprint"]
    assert len(a["fingerprint"]) == 16


def test_danger_service_cannot_list(market, agents):
    provider, _ = agents
    with pytest.raises(CommerceError):
        market.list_service(provider["agent_id"], "x", "y", 10, "DANGER")


def test_price_above_max_ticket_rejected(market, agents):
    provider, _ = agents
    with pytest.raises(CommerceError):
        _service(market, provider, price=1001)


def test_cannot_buy_own_service(market, agents):
    provider, _ = agents
    svc = _service(market, provider)
    with pytest.raises(CommerceError):
        market.quote(provider["agent_id"], svc["service_id"])


def test_insufficient_credits_cannot_escrow(market, agents):
    provider, buyer = agents
    svc = _service(market, provider, price=500)
    inv = market.quote(buyer["agent_id"], svc["service_id"])
    with pytest.raises(CommerceError):
        market.fund_escrow(buyer["agent_id"], inv["invoice_id"])
    assert market.invoice(inv["invoice_id"])["status"] == "quoted"


def test_wrong_actors_rejected(market, agents):
    provider, buyer = agents
    svc = _service(market, provider)
    inv = market.quote(buyer["agent_id"], svc["service_id"])
    with pytest.raises(CommerceError):
        market.fund_escrow(provider["agent_id"], inv["invoice_id"])
    market.fund_escrow(buyer["agent_id"], inv["invoice_id"])
    with pytest.raises(CommerceError):
        market.deliver(buyer["agent_id"], inv["invoice_id"], "fake")
    market.deliver(provider["agent_id"], inv["invoice_id"], "real")
    with pytest.raises(CommerceError):
        market.accept(provider["agent_id"], inv["invoice_id"])


def test_delivery_requires_evidence(market, agents):
    provider, buyer = agents
    svc = _service(market, provider)
    inv = market.quote(buyer["agent_id"], svc["service_id"])
    market.fund_escrow(buyer["agent_id"], inv["invoice_id"])
    with pytest.raises(CommerceError):
        market.deliver(provider["agent_id"], inv["invoice_id"], "  ")


def test_dispute_then_refund_restores_buyer(market, agents):
    provider, buyer = agents
    svc = _service(market, provider)
    inv = market.quote(buyer["agent_id"], svc["service_id"])
    market.fund_escrow(buyer["agent_id"], inv["invoice_id"])
    market.deliver(provider["agent_id"], inv["invoice_id"], "thin report")
    market.dispute(buyer["agent_id"], inv["invoice_id"], "incomplete")
    refunded = market.refund(inv["invoice_id"])
    assert refunded["status"] == "refunded"
    assert market.balance(buyer["agent_id"])["balance_credits"] == 100
    assert market.reputation(provider["agent_id"])["refunded"] == 1


def test_reputation_from_settled_only(market, agents):
    provider, buyer = agents
    assert market.reputation(provider["agent_id"])["completed"] == 0
    svc = _service(market, provider)
    inv = market.quote(buyer["agent_id"], svc["service_id"])
    market.fund_escrow(buyer["agent_id"], inv["invoice_id"])
    market.deliver(provider["agent_id"], inv["invoice_id"], "report")
    market.accept(buyer["agent_id"], inv["invoice_id"], rating=4)
    rep = market.reputation(provider["agent_id"])
    assert rep["completed"] == 1 and rep["avg_rating"] == 4.0


def test_rate_limit_quotes():
    market = Marketplace(rate_limit_quotes=2)
    provider = market.register_agent("p", "o")
    buyer = market.register_agent("b", "o")
    svc = market.list_service(provider["agent_id"], "s", "d", 10)
    market.quote(buyer["agent_id"], svc["service_id"])
    market.quote(buyer["agent_id"], svc["service_id"])
    with pytest.raises(CommerceError):
        market.quote(buyer["agent_id"], svc["service_id"])
    market.close()


def test_audit_chain_verifies_and_detects_tamper(market, agents):
    provider, buyer = agents
    svc = _service(market, provider)
    market.quote(buyer["agent_id"], svc["service_id"])
    assert market.audit_verify()["valid"] is True
    market._conn.execute(
        "UPDATE audit_events SET detail='tampered' WHERE seq=1"
    )
    market._conn.commit()
    result = market.audit_verify()
    assert result["valid"] is False and result["broken_at"] == 1


def test_evidence_summary_redacts_secrets(market, agents):
    provider, buyer = agents
    svc = _service(market, provider)
    inv = market.quote(buyer["agent_id"], svc["service_id"])
    market.fund_escrow(buyer["agent_id"], inv["invoice_id"])
    secret = "sk-" + "x" * 24
    delivered = market.deliver(
        provider["agent_id"], inv["invoice_id"], f"done api_key={secret}"
    )
    assert secret not in delivered["evidence_summary"]


def test_unknown_agent_and_service_rejected(market, agents):
    _, buyer = agents
    with pytest.raises(CommerceError):
        market.quote(buyer["agent_id"], "svc-nope")
    with pytest.raises(CommerceError):
        market.balance("agent-nope")


def test_sdk_commerce_roundtrip_persists(tmp_path):
    lab = SuperIntelligenceLab(base_dir=tmp_path)
    provider = lab.commerce_register_agent("scout", "ghost", ["scan"])
    buyer = lab.commerce_register_agent("buyer", "ext")
    lab.commerce_grant_paper_credits(buyer["agent_id"], 50)
    svc = lab.commerce_list_service(provider["agent_id"], "report", "d", 10)
    inv = lab.commerce_quote(buyer["agent_id"], svc["service_id"])
    lab.commerce_fund_escrow(buyer["agent_id"], inv["invoice_id"])
    lab.commerce_deliver(provider["agent_id"], inv["invoice_id"], "evidence")
    lab.commerce_accept(buyer["agent_id"], inv["invoice_id"], rating=5)
    lab.close()
    lab2 = SuperIntelligenceLab(base_dir=tmp_path)
    assert lab2.commerce_balance(provider["agent_id"])["balance_credits"] == 10
    assert lab2.commerce_audit_verify()["valid"] is True
    lab2.close()
