import sys, os, asyncio
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from agents import fraud_agent, audit_agent, support_agent

def test_fraud_approves():
    r = asyncio.run(fraud_agent({"evidence": [{"type": "chargeback"}, {"type": "suspicious_ip"}], "confidence": 0.9}))
    assert r["decision"] == "APPROVE"

def test_fraud_rejects():
    r = asyncio.run(fraud_agent({"evidence": [], "confidence": 0.3}))
    assert r["decision"] == "REJECT"

def test_audit_approves():
    r = asyncio.run(audit_agent({"evidence": [{"type": "a"}, {"type": "b"}], "confidence": 0.8}))
    assert r["decision"] == "APPROVE"

def test_audit_rejects():
    r = asyncio.run(audit_agent({"evidence": [], "confidence": 0.3}))
    assert r["decision"] == "REJECT"

def test_support_rejects():
    r = asyncio.run(support_agent({"evidence": [{"type": "chargeback"}], "confidence": 0.9}))
    assert r["decision"] == "REJECT"

def test_support_approves():
    r = asyncio.run(support_agent({"evidence": [{"type": "customer_report"}], "confidence": 0.9}))
    assert r["decision"] == "APPROVE"
