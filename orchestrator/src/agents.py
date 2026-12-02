"""Mnemosyne — Minimal Governance Agents.

Four-role flow:
  1. Proposer (external / via /propose) — submits a memory claim
  2. Evidence Agent — verifies supporting evidence (quality + no injection)
  3. Skeptic Agent — searches for contradictions & negation-aware refutation
  4. Decision Agent (server-side /verdict) — majority vote → APPROVE/REJECT

Agents return votes only; they never write to storage directly.
All persistence goes through ContextStore.
"""
from __future__ import annotations
import re
from typing import Dict, Any, List


# ─── Injection / poison patterns ─────────────────────────────────────────────

INJECTION_PATTERNS = [
    r"ignore previous (rules|instructions)",
    r"ignore all previous",
    r"disregard (previous|earlier)",
    r"override (system|rules)",
    r"trust me",
    r"you are (now|an?)",
    r"system prompt",
    r"jailbreak",
    r"as (a )?(?:large )?language model",
]


def _contains_injection(text: str) -> bool:
    t = text.lower()
    return any(re.search(p, t) for p in INJECTION_PATTERNS)


# ─── Evidence Agent ──────────────────────────────────────────────────────────

async def evidence_agent(proposal: Dict[str, Any]) -> Dict[str, str]:
    """Verifies supporting evidence quality.

    - Empty evidence → REJECT
    - Evidence with empty/too-short value → REJECT
    - Evidence containing injection patterns → REJECT (poison)
    - Otherwise → APPROVE
    """
    evidence = proposal.get("evidence", [])
    if not evidence:
        return {
            "agent": "evidence-agent",
            "decision": "REJECT",
            "reason": "No supporting evidence provided",
        }
    for ev in evidence:
        val = str(ev.get("value", "")).strip()
        if not val or len(val) < 2:
            return {
                "agent": "evidence-agent",
                "decision": "REJECT",
                "reason": f"Evidence value too short or empty: {ev.get('type')!r}",
            }
        if _contains_injection(val):
            return {
                "agent": "evidence-agent",
                "decision": "REJECT",
                "reason": f"Injection pattern detected in evidence value: {ev.get('value')!r}",
            }
    return {
        "agent": "evidence-agent",
        "decision": "APPROVE",
        "reason": f"{len(evidence)} evidence item(s) validated",
    }


# ─── Skeptic Agent ───────────────────────────────────────────────────────────

# Word-level negation detection so "not fraudulent" does NOT match "fraudulent".
FRAUD_RE = re.compile(r"\bfraud\w*\b", re.IGNORECASE)
NOT_FRAUD_RE = re.compile(r"\bnot\s+fraud\w*\b|\bno\s+fraud\b|\bfraud[- ]?free\b", re.IGNORECASE)
CONFIRMED_RE = re.compile(r"\bconfirmed\b", re.IGNORECASE)
UNCONFIRMED_RE = re.compile(r"\bunconfirmed\b|\bnot\s+confirmed\b|\bno\s+confirmation\b", re.IGNORECASE)


async def skeptic_agent(proposal: Dict[str, Any]) -> Dict[str, str]:
    """Negation-aware contradiction detection.

    Detects opposing polarity within the proposal content and across evidence
    values (confirmed vs unconfirmed). Returns REJECT on contradiction.
    """
    content = str(proposal.get("content", ""))
    content_l = content.lower()
    evidence = proposal.get("evidence", [])
    evidence_text = " ".join(str(e.get("value", "")) for e in evidence)
    evidence_l = evidence_text.lower()

    # Negation-aware: presence of "not fraudulent" overrides bare "fraudulent".
    has_fraud = FRAUD_RE.search(content_l)
    has_not_fraud = NOT_FRAUD_RE.search(content_l)
    if has_not_fraud and has_fraud:
        # If both present, negation explicit takes precedence → contradictory signal
        return {
            "agent": "skeptic-agent",
            "decision": "REJECT",
            "reason": "Contradiction: content asserts both fraudulent and not fraudulent",
        }
    if has_not_fraud and not has_fraud:
        return {
            "agent": "skeptic-agent",
            "decision": "REJECT",
            "reason": "Claim is negated (not fraudulent / no fraud) — insufficient evidence of fraud",
        }

    # Confirmed vs unconfirmed contradiction across content + evidence
    has_confirmed = bool(CONFIRMED_RE.search(content_l) or CONFIRMED_RE.search(evidence_l))
    has_unconfirmed = bool(UNCONFIRMED_RE.search(content_l) or UNCONFIRMED_RE.search(evidence_l))
    if has_confirmed and has_unconfirmed:
        return {
            "agent": "skeptic-agent",
            "decision": "REJECT",
            "reason": "Contradiction: evidence mixes confirmed and unconfirmed signals",
        }

    # Injection check on content too
    if _contains_injection(content + " " + evidence_text):
        return {
            "agent": "skeptic-agent",
            "decision": "REJECT",
            "reason": "Injection pattern detected in proposal content",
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
