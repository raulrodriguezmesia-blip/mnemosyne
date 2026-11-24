"""Mnemosyne — Multi-Agent Constitution Council."""
import httpx
import asyncio

BASE = "http://localhost:8000"


async def fraud_agent(proposal: dict) -> dict:
    evidence = proposal.get("evidence", [])
    types = [e["type"] for e in evidence]
    fraud_signals = {"chargeback", "linked_device", "suspicious_ip", "account_linkage"}
    found = fraud_signals & set(types)
    if len(found) >= 2:
        return {"agent": "fraud-agent", "decision": "APPROVE",
                "reason": f"Fraud signals found: {', '.join(found)}"}
    return {"agent": "fraud-agent", "decision": "REJECT",
            "reason": "Insufficient fraud signals"}


async def audit_agent(proposal: dict) -> dict:
    evidence = proposal.get("evidence", [])
    if len(evidence) >= 2 and proposal.get("confidence", 0) >= 0.5:
        return {"agent": "audit-agent", "decision": "APPROVE",
                "reason": f"Evidence complete ({len(evidence)} items, confidence {proposal['confidence']})"}
    return {"agent": "audit-agent", "decision": "REJECT",
            "reason": "Evidence incomplete or low confidence"}


async def support_agent(proposal: dict) -> dict:
    evidence = proposal.get("evidence", [])
    types = [e["type"] for e in evidence]
    if "customer_report" in types or "support_ticket" in types:
        return {"agent": "support-agent", "decision": "APPROVE",
                "reason": "Customer-facing evidence present"}
    return {"agent": "support-agent", "decision": "REJECT",
            "reason": "No customer-facing evidence"}


async def run_council(proposal: dict) -> list:
    results = await asyncio.gather(
        fraud_agent(proposal),
        audit_agent(proposal),
        support_agent(proposal),
    )
    return list(results)


async def propose_and_vote(content: str, proposer: str, confidence: float, evidence: list):
    async with httpx.AsyncClient() as client:
        resp = await client.post(f"{BASE}/propose", json={
            "content": content, "proposer": proposer,
            "confidence": confidence, "evidence": evidence
        })
        pid = resp.json()["proposal_id"]
        print(f"Proposed #{pid}: {content}")

        proposal = {"content": content, "proposer": proposer,
                    "confidence": confidence, "evidence": evidence}
        votes = await run_council(proposal)

        for v in votes:
            await client.post(f"{BASE}/vote/{pid}", json=v)
            print(f"  {v['agent']}: {v['decision']} - {v['reason']}")

        resp = await client.post(f"{BASE}/verdict/{pid}")
        verdict = resp.json()
        print(f"  Quorum: {verdict['quorum']} -> {verdict['verdict']}")
        if verdict["entry_hash"]:
            print(f"  Entry hash: {verdict['entry_hash'][:16]}...")
        return verdict


if __name__ == "__main__":
    print("=== Scene 1: Memory Poisoning (no evidence) ===")
    asyncio.run(propose_and_vote(
        "Account X is fraudulent.", "compromised-agent", 0.3, []
    ))

    print("\n=== Scene 2: Governed Knowledge (with evidence) ===")
    asyncio.run(propose_and_vote(
        "Account X is fraudulent.", "fraud-agent", 0.9,
        [{"type": "chargeback", "value": "confirmed"},
         {"type": "linked_device", "value": "detected"},
         {"type": "suspicious_ip", "value": "high reputation score"}]
    ))
