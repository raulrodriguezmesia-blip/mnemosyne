"""Mnemosyne — Minimal Governance Agents.

Four-role flow:
  1. Proposer (external / via /propose) — submits a memory claim
  2. Evidence Agent — verifies that supporting evidence exists
  3. Skeptic Agent — searches for contradictions / insufficient signals
  4. Decision Agent (server-side /verdict) — majority vote → APPROVE/REJECT

Agents return votes only; they never write to storage directly.
All persistence goes through ContextStore.
"""
from __future__ import annotations
from typing import Dict, Any, List


# ─── Evidence Agent ──────────────────────────────────────────────────────────

async def evidence_agent(proposal: Dict[str, Any]) -> Dict[str, str]:
    """Verifies that the proposal carries supporting evidence items.

    - If evidence is empty → REJECT (no support)
    - If evidence count >= 1 → APPROVE (evidence present)
    """
    evidence = proposal.get("evidence", [])
    if not evidence:
        return {
            "agent": "evidence-agent",
            "decision": "REJECT",
            "reason": "No supporting evidence provided",
        }
    return {
        "agent": "evidence-agent",
        "decision": "APPROVE",
        "reason": f"{len(evidence)} evidence item(s) present",
    }


# ─── Skeptic Agent ───────────────────────────────────────────────────────────

CONTRADICTION_SIGNALS = [
    "is fraudulent",
    "is not fraudulent",
    "approved",
    "denied",
    "confirmed",
    "unconfirmed",
]


async def skeptic_agent(proposal: Dict[str, Any]) -> Dict[str, str]:
    """Searches for internal contradictions or weak signals.

    Looks for opposing claims in content and evidence values.
    Returns REJECT if contradiction detected, APPROVE otherwise.
    """
    content = proposal.get("content", "").lower()
    evidence = proposal.get("evidence", [])
    evidence_text = " ".join(str(e.get("value", "")) for e in evidence).lower()

    # Simple contradiction detection: opposing polarity terms in content
    has_fraud = "fraudulent" in content or "fraud" in content
    has_not_fraud = "not fraudulent" in content or "no fraud" in content
    has_confirmed = "confirmed" in content or "confirmed" in evidence_text
    has_unconfirmed = "unconfirmed" in content or "unconfirmed" in evidence_text

    if has_fraud and has_not_fraud:
        return {
            "agent": "skeptic-agent",
            "decision": "REJECT",
            "reason": "Contradiction: content asserts both fraudulent and not fraudulent",
        }
    if has_confirmed and has_unconfirmed:
        return {
            "agent": "skeptic-agent",
            "decision": "REJECT",
            "reason": "Contradiction: evidence mixes confirmed and unconfirmed signals",
        }

    return {
        "agent": "skeptic-agent",
        "decision": "APPROVE",
        "reason": "No contradictions detected",
    }


# ─── Decision Agent (server-side helper) ─────────────────────────────────────

async def decision_agent(votes: List[Dict[str, str]]) -> str:
    """Majority decision from collected votes.

    - No votes → REVIEW
    - Majority APPROVE → APPROVE
    - Otherwise → REJECT
    """
    if not votes:
        return "REVIEW"
    approve_count = sum(1 for v in votes if v.get("decision") == "APPROVE")
    if approve_count > len(votes) / 2:
        return "APPROVE"
    return "REJECT"