import sys, os, asyncio
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from agents import evidence_agent, skeptic_agent, decision_agent


def test_evidence_agent_approves_when_evidence_present():
    proposal = {"content": "Account X is fraudulent.", "evidence": [{"type": "chargeback", "value": "confirmed"}]}
    r = asyncio.run(evidence_agent(proposal))
    assert r["decision"] == "APPROVE"
    assert "1 evidence" in r["reason"]


def test_evidence_agent_rejects_when_no_evidence():
    proposal = {"content": "Account X is fraudulent.", "evidence": []}
    r = asyncio.run(evidence_agent(proposal))
    assert r["decision"] == "REJECT"
    assert "No supporting evidence" in r["reason"]


def test_skeptic_agent_approves_when_no_contradiction():
    proposal = {"content": "Chargeback pattern detected.", "evidence": [{"type": "chargeback", "value": "confirmed"}]}
    r = asyncio.run(skeptic_agent(proposal))
    assert r["decision"] == "APPROVE"


def test_skeptic_agent_rejects_on_contradiction():
    proposal = {"content": "Account is fraudulent and not fraudulent.", "evidence": []}
    r = asyncio.run(skeptic_agent(proposal))
    assert r["decision"] == "REJECT"
    assert "Contradiction" in r["reason"]


def test_decision_agent_approves_on_majority():
    votes = [
        {"agent": "evidence-agent", "decision": "APPROVE", "reason": "ok"},
        {"agent": "skeptic-agent", "decision": "APPROVE", "reason": "ok"},
        {"agent": "governance-agent", "decision": "REJECT", "reason": "ok"},
    ]
    r = asyncio.run(decision_agent(votes))
    assert r == "APPROVE"


def test_decision_agent_rejects_on_majority():
    votes = [
        {"agent": "evidence-agent", "decision": "REJECT", "reason": "ok"},
        {"agent": "skeptic-agent", "decision": "REJECT", "reason": "ok"},
        {"agent": "governance-agent", "decision": "APPROVE", "reason": "ok"},
    ]
    r = asyncio.run(decision_agent(votes))
    assert r == "REJECT"


def test_decision_agent_review_when_no_votes():
    r = asyncio.run(decision_agent([]))
    assert r == "REVIEW"
