"""Mnemosyne Backend - FastAPI + ContextStore (SQLite / Meko pluggable)."""
from __future__ import annotations
import os
import sys
import html

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from fastapi import FastAPI, HTTPException, Body
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field
from typing import List, Optional

from context_store import (
    ContextStore,
    SQLiteContextStore,
    MemoryProposal as StoreMemoryProposal,
    EvidenceItem as StoreEvidenceItem,
    Vote as StoreVote,
    KnowledgeRecord,
    DecisionTrace,
    VALID_DECISIONS,
)

# ─── Configuration ──────────────────────────────────────────────────────────
DB_PATH = os.getenv("MNEMOSYNE_DB_PATH", "mnemosyne.db")
USE_MEKO = os.getenv("MNEMOSYNE_USE_MEKO", "false").lower() == "true"

# ─── Pydantic Models (API layer) ────────────────────────────────────────────

class EvidenceItem(BaseModel):
    type: str
    value: str


class MemoryProposal(BaseModel):
    content: str
    proposer: str
    confidence: float = Field(default=0.5, ge=0.0, le=1.0)
    evidence: List[EvidenceItem] = []


class Vote(BaseModel):
    agent: str = Field(..., min_length=1)
    decision: str = Field(..., pattern="^(APPROVE|REJECT)$")
    reason: str = ""


class SearchRequest(BaseModel):
    query: str
    limit: int = Field(default=10, ge=1, le=100)


class ArtifactRequest(BaseModel):
    artifact_type: str
    payload: dict


# ─── Store Initialization ───────────────────────────────────────────────────

def create_store() -> ContextStore:
    if USE_MEKO:
        from context_store import MekoContextStore
        return MekoContextStore(
            mcp_endpoint=os.getenv("MEKO_MCP_ENDPOINT", ""),
            datapack_id=os.getenv("MEKO_DATAPACK_ID", ""),
            api_key=os.getenv("MEKO_API_KEY", ""),
        )
    return SQLiteContextStore(DB_PATH)


store: ContextStore = create_store()


# ─── Lifespan ────────────────────────────────────────────────────────────────
# @app.on_event("startup") is deprecated; use lifespan
from contextlib import asynccontextmanager

@asynccontextmanager
async def lifespan(app: FastAPI):
    store.init()
    yield

app = FastAPI(title="Mnemosyne", version="0.3.0", lifespan=lifespan)


# ─── Helpers ────────────────────────────────────────────────────────────────

def esc(s: str) -> str:
    return html.escape(str(s))


# ─── Health ──────────────────────────────────────────────────────────────────

@app.get("/health")
def health():
    return {"status": "ok", "service": "mnemosyne", "backend": "meko" if USE_MEKO else "sqlite"}


# ─── Proposals (Private Memory) ──────────────────────────────────────────────

@app.post("/propose")
def propose(proposal: MemoryProposal):
    store_proposal = StoreMemoryProposal(
        content=proposal.content,
        proposer=proposal.proposer,
        confidence=proposal.confidence,
        evidence=[StoreEvidenceItem(e.type, e.value) for e in proposal.evidence],
    )
    proposal_id = store.add_private_memory(store_proposal)
    return {"proposal_id": proposal_id, "status": "PROPOSED"}


@app.get("/proposals")
def list_proposals():
    proposals = store.list_proposals()
    return [
        {
            "content": p.content,
            "proposer": p.proposer,
            "confidence": p.confidence,
            "evidence": [{"type": e.type, "value": e.value} for e in p.evidence],
            "metadata": p.metadata,
        }
        for p in proposals
    ]


# ─── Votes ───────────────────────────────────────────────────────────────────

@app.post("/vote/{proposal_id}")
def vote(proposal_id: int, v: Vote):
    prop = store.get_proposal(proposal_id)
    if not prop:
        raise HTTPException(404, "Proposal not found")
    if prop.status in {"APPROVE", "REJECT", "REVIEW"}:
        raise HTTPException(400, "Proposal already finalized; cannot vote")
    if v.decision not in VALID_DECISIONS:
        raise HTTPException(400, f"Invalid decision: {v.decision}")
    try:
        store_vote = StoreVote(agent=v.agent, decision=v.decision, reason=v.reason)
        store.cast_vote(proposal_id, store_vote)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"status": "VOTED", "agent": v.agent, "decision": v.decision}


@app.get("/proposals/{proposal_id}/votes")
def get_votes(proposal_id: int):
    votes = store.get_votes(proposal_id)
    return [{"agent": v.agent, "decision": v.decision, "reason": v.reason} for v in votes]


# ─── Verdict + Promotion ─────────────────────────────────────────────────────

@app.post("/verdict/{proposal_id}")
def verdict(proposal_id: int):
    try:
        record = store.finalize_verdict(proposal_id)
        store.promote_to_shared(record)
    except ValueError as e:
        raise HTTPException(404, str(e))

    trace = store.create_decision_trace(proposal_id)
    return {
        "proposal_id": proposal_id,
        "verdict": record.verdict,
        "votes": [{"agent": v.agent, "decision": v.decision, "reason": v.reason} for v in trace.votes],
        "quorum": record.quorum,
        "entry_hash": record.entry_hash,
    }


# ─── Explain / Verify ────────────────────────────────────────────────────────

@app.get("/explain/{record_id}")
def explain(record_id: int):
    record = store.get_record(record_id)
    if not record:
        raise HTTPException(404, "Knowledge record not found")
    trace = store.create_decision_trace(record.proposal_id)
    return {
        "record_id": record_id,
        "content": record.content,
        "proposer": record.proposer,
        "verdict": record.verdict,
        "quorum": record.quorum,
        "evidence": [{"type": e.type, "value": e.value} for e in trace.evidence],
        "votes": [{"agent": v.agent, "decision": v.decision, "reason": v.reason} for v in trace.votes],
        "entry_hash": record.entry_hash,
        "prev_hash": record.prev_hash,
        "relevance_weight": record.relevance_weight,
        "created_at": record.created_at,
    }


@app.get("/verify")
def verify():
    return store.verify_chain()


# ─── Shared Memory (Post-Governance) ─────────────────────────────────────────

@app.get("/knowledge")
def list_knowledge():
    records = store.list_shared()
    return [
        {
            "id": r.id,
            "content": r.content,
            "proposer": r.proposer,
            "verdict": r.verdict,
            "quorum": r.quorum,
            "relevance_weight": r.relevance_weight,
            "created_at": r.created_at,
        }
        for r in records
    ]


@app.get("/knowledge/{record_id}")
def get_knowledge(record_id: int):
    record = store.get_record(record_id)
    if not record:
        raise HTTPException(404, "Record not found")
    return {
        "id": record.id,
        "content": record.content,
        "proposer": record.proposer,
        "verdict": record.verdict,
        "quorum": record.quorum,
        "relevance_weight": record.relevance_weight,
        "last_accessed": record.last_accessed,
        "created_at": record.created_at,
    }


@app.post("/knowledge/search")
def search_knowledge(body: SearchRequest = Body(...)):
    records = store.search_shared(body.query, body.limit)
    return [
        {
            "id": r.id,
            "content": r.content,
            "proposer": r.proposer,
            "verdict": r.verdict,
            "quorum": r.quorum,
            "relevance_weight": r.relevance_weight,
            "created_at": r.created_at,
        }
        for r in records
    ]


# ─── Memory Decay ────────────────────────────────────────────────────────────

@app.post("/decay")
def apply_decay(half_life_hours: float = 24.0, threshold: float = 0.1):
    return store.apply_decay(half_life_hours, threshold)


@app.post("/access/{record_id}")
def access_record(record_id: int):
    try:
        weight = store.access_record(record_id)
        return {"record_id": record_id, "relevance_weight": weight}
    except ValueError as e:
        raise HTTPException(404, str(e))


# ─── Artifacts ────────────────────────────────────────────────────────────────

@app.post("/artifacts/{record_id}")
def create_artifact(record_id: int, body: ArtifactRequest = Body(...)):
    artifact_id = store.store_artifact(record_id, body.artifact_type, body.payload)
    return {"artifact_id": artifact_id, "record_id": record_id, "artifact_type": body.artifact_type}


@app.get("/artifacts/{artifact_id}")
def get_artifact(artifact_id: int):
    artifact = store.get_artifact(artifact_id)
    if not artifact:
        raise HTTPException(404, "Artifact not found")
    return artifact


# ─── Demo UI (HTML with XSS-safe rendering) ────────────────────────────────

DEMO_HTML = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Mnemosyne — Governed Knowledge Infrastructure</title>
<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&display=swap" rel="stylesheet">
<style>
:root{--bg:#0b1220;--card:#111b2e;--card2:#162235;--border:#1e2f4a;--primary:#3b82f6;--primary2:#2563eb;--success:#10b981;--danger:#ef4444;--warning:#f59e0b;--text:#e2e8f0;--muted:#94a3b8;--dim:#64748b}
*{box-sizing:border-box;margin:0;padding:0}
body{font-family:'Inter',system-ui,sans-serif;background:var(--bg);color:var(--text);min-height:100vh;line-height:1.5}
.header{padding:28px 40px;border-bottom:1px solid var(--border);background:linear-gradient(180deg,rgba(59,130,246,.06) 0%,transparent 100%)}
.header h1{font-size:26px;font-weight:800;letter-spacing:-.02em;display:flex;align-items:center;gap:12px}
.header .sub{font-size:13px;color:var(--muted);margin-top:4px;letter-spacing:.04em}
.header .flow{display:flex;gap:8px;margin-top:14px;align-items:center}
.header .flow span{font-size:11px;font-weight:600;color:var(--muted);padding:4px 12px;border:1px solid var(--border);border-radius:20px;background:var(--card)}
.header .flow .arrow{color:var(--dim);font-size:12px}
.container{max-width:900px;margin:0 auto;padding:32px 24px 80px}
.grid{display:grid;grid-template-columns:1fr 1fr;gap:20px}
.card{background:var(--card);border:1px solid var(--border);border-radius:16px;padding:24px;box-shadow:0 8px 32px rgba(0,0,0,.28);transition:box-shadow .2s,border-color .2s}
.card:hover{border-color:rgba(59,130,246,.4);box-shadow:0 12px 40px rgba(0,0,0,.38)}
.card.full{grid-column:1/-1}
.card h2{font-size:15px;font-weight:700;margin-bottom:6px;display:flex;align-items:center;gap:8px}
.card .desc{font-size:12px;color:var(--muted);margin-bottom:18px}
label{display:block;font-size:11px;font-weight:600;color:var(--muted);margin:12px 0 5px;text-transform:uppercase;letter-spacing:.06em}
input,textarea{width:100%;background:var(--bg);border:1px solid var(--border);border-radius:10px;padding:10px 13px;color:var(--text);font-family:'Inter',sans-serif;font-size:13px;transition:border-color .2s,box-shadow .2s}
input:focus,textarea:focus{outline:none;border-color:var(--primary);box-shadow:0 0 0 3px rgba(59,130,246,.15)}
textarea{resize:vertical;min-height:48px}
.btn{background:var(--primary);color:#fff;border:none;border-radius:10px;padding:11px 20px;font-size:13px;font-weight:600;font-family:'Inter',sans-serif;cursor:pointer;transition:background .15s,transform .1s;margin-top:14px;display:inline-flex;align-items:center;gap:6px}
.btn:hover{background:var(--primary2)}
.btn:active{transform:scale(.98)}
.btn.success{background:var(--success)}
.btn.success:hover{background:#0ea775}
.btn.danger{background:var(--danger)}
.btn.danger:hover{background:#dc2626}
.btn.ghost{background:transparent;border:1px solid var(--border);color:var(--muted)}
.btn.ghost:hover{border-color:var(--primary);color:var(--text)}
.result{margin-top:16px;font-size:13px}
.verdict{font-size:20px;font-weight:800;margin:6px 0 10px}
.verdict.approve{color:var(--success)}
.verdict.reject{color:var(--danger)}
.verdict.review{color:var(--warning)}
.vote-row{display:flex;align-items:center;gap:10px;padding:9px 12px;background:var(--card2);border-radius:10px;margin:6px 0;font-size:13px}
.vote-row .icon{font-size:16px}
.vote-row .agent{flex:1;font-weight:600}
.vote-row .decision{font-weight:700;font-size:12px;text-transform:uppercase;letter-spacing:.04em}
.vote-row .decision.approve{color:var(--success)}
.vote-row .decision.reject{color:var(--danger)}
.vote-row .reason{color:var(--dim);font-size:11px;max-width:180px;text-align:right}
.hash{font-family:monospace;font-size:11px;color:var(--dim);margin-top:10px;word-break:break-all;background:var(--bg);padding:8px 12px;border-radius:8px;border:1px solid var(--border)}
.badge{display:inline-block;font-size:10px;font-weight:700;padding:3px 9px;border-radius:20px;text-transform:uppercase;letter-spacing:.06em}
.badge.approve{background:rgba(16,185,129,.15);color:var(--success)}
.badge.reject{background:rgba(239,68,68,.15);color:var(--danger)}
.badge.review{background:rgba(245,158,11,.15);color:var(--warning)}
.row2{display:grid;grid-template-columns:1fr 1fr;gap:12px}
.row3{display:grid;grid-template-columns:1fr 1fr 1fr;gap:12px}
.meta-grid{display:grid;grid-template-columns:auto 1fr;gap:6px 16px;font-size:12px;margin-top:12px}
.meta-grid .k{color:var(--muted);font-weight:600}
.meta-grid .v{color:var(--text)}
.footer{text-align:center;padding:30px;color:var(--dim);font-size:11px}
.footer a{color:var(--primary);text-decoration:none}
@media(max-width:680px){.grid,.row2,.row3{grid-template-columns:1fr}}
</style></head><body>

<div class="header">
  <h1>🏛️ Mnemosyne</h1>
  <div class="sub">Governed Knowledge Infrastructure for Agent Societies</div>
  <div class="flow">
    <span>Propose</span><span class="arrow">→</span>
    <span>Evidence Agent</span><span class="arrow">→</span>
    <span>Skeptic Agent</span><span class="arrow">→</span>
    <span>Decision</span><span class="arrow">→</span>
    <span>Shared Memory</span>
  </div>
</div>

<div class="container">
  <div class="grid">

    <div class="card">
      <h2>📝 Knowledge Proposal</h2>
      <div class="desc">Submit a knowledge claim with supporting evidence.</div>
      <label>Content</label>
      <textarea id="content" rows="2">User 123 is fraudulent.</textarea>
      <div class="row2">
        <div><label>Proposer Agent</label><input id="proposer" value="fraud-agent"></div>
        <div><label>Confidence (0–1)</label><input id="confidence" value="0.9" type="number" step="0.1" min="0" max="1"></div>
      </div>
      <label>Evidence (JSON array)</label>
      <textarea id="evidence" rows="3">[{"type":"chargeback","value":"confirmed"},{"type":"linked_device","value":"detected"}]</textarea>
      <button class="btn" onclick="propose()">📝 Submit Proposal</button>
      <div id="proposal-result" class="result"></div>
    </div>

    <div class="card">
      <h2>🏛️ Governance Council</h2>
      <div class="desc">Multi-agent review before knowledge becomes shared memory.</div>
      <label>Proposal ID</label>
      <input id="pid" placeholder="Auto-filled after proposal">
      <button class="btn" onclick="runCouncil()">⚖️ Run Evidence + Skeptic Review</button>
      <button class="btn success" onclick="decide()">✅ Final Decision</button>
      <div id="vote-result" class="result"></div>
    </div>

    <div class="card full">
      <h2>🔍 Forensic Audit</h2>
      <div class="desc">Explain any decision. Verify chain integrity.</div>
      <div class="row2">
        <div>
          <label>Record ID</label>
          <input id="rid" placeholder="Knowledge record ID">
          <button class="btn ghost" onclick="explain()">🔍 Explain</button>
          <button class="btn ghost" onclick="verify()">✅ Verify Chain</button>
        </div>
      </div>
      <div id="audit-result" class="result"></div>
    </div>

    <div class="card">
      <h2>⏳ Memory Lifecycle</h2>
      <div class="desc">Apply decay to stale knowledge. Prevent memory rot.</div>
      <button class="btn ghost" onclick="decay()">⏳ Apply Decay</button>
      <div id="decay-result" class="result"></div>
    </div>

    <div class="card">
      <h2>🧠 Shared Memory</h2>
      <div class="desc">Search approved knowledge available to all agents.</div>
      <label>Search Query</label>
      <input id="search-query" placeholder="e.g., fraud, chargeback">
      <button class="btn ghost" onclick="search()">🔎 Search</button>
      <div id="search-result" class="result"></div>
    </div>

  </div>
  <div class="footer">Mnemosyne v0.3.0 — <a href="https://mekodata.ai">Meko Context Engine</a></div>
</div>

<script>
let lastProposalId = null;

function esc(s) {
  return s.replace(/&/g, "&").replace(/</g, "<").replace(/>/g, ">").replace(/"/g, "&#34;").replace(/'/g, "&#39;");
}

async function propose() {
  const content = document.getElementById('content').value;
  const proposer = document.getElementById('proposer').value;
  const confidence = parseFloat(document.getElementById('confidence').value);
  let evidence = [];
  try { evidence = JSON.parse(document.getElementById('evidence').value); } catch {}
  const res = await fetch('/propose', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({content, proposer, confidence, evidence})});
  const data = await res.json();
  lastProposalId = data.proposal_id;
  document.getElementById('pid').value = data.proposal_id;
  document.getElementById('proposal-result').innerHTML = '<span class="badge approve">PROPOSED</span> ID: ' + data.proposal_id;
}

async function runCouncil() {
  const pid = document.getElementById('pid').value;
  if (!pid) return alert('Create a proposal first');
  const res = await fetch('/council/' + pid, {method: 'POST'});
  const data = await res.json();
  let html = '<div class="verdict ' + (data.decision === 'APPROVE' ? 'approve' : data.decision === 'REJECT' ? 'reject' : 'review') + '">' + esc(data.decision) + '</div>';
  data.votes.forEach(v => {
    html += '<div class="vote-row"><span class="icon">' + (v.decision === 'APPROVE' ? '✅' : '❌') + '</span><span class="agent">' + esc(v.agent) + '</span><span class="decision ' + v.decision.toLowerCase() + '">' + esc(v.decision) + '</span><span class="reason">' + esc(v.reason) + '</span></div>';
  });
  document.getElementById('vote-result').innerHTML = html;
}

async function decide() {
  const pid = document.getElementById('pid').value;
  if (!pid) return alert('Create a proposal first');
  const res = await fetch('/verdict/' + pid, {method: 'POST'});
  const data = await res.json();
  let html = '<div class="verdict ' + (data.verdict === 'APPROVE' ? 'approve' : data.verdict === 'REJECT' ? 'reject' : 'review') + '">' + esc(data.verdict) + '</div>';
  html += '<div class="hash">Entry Hash: ' + esc(data.entry_hash || 'N/A') + '</div>';
  document.getElementById('vote-result').innerHTML += html;
}

async function explain() {
  const rid = document.getElementById('rid').value;
  if (!rid) return alert('Enter record ID');
  const res = await fetch('/explain/' + rid);
  const data = await res.json();
  let html = '<div class="verdict ' + (data.verdict === 'APPROVE' ? 'approve' : data.verdict === 'REJECT' ? 'reject' : 'review') + '">' + esc(data.verdict) + '</div>';
  html += '<div class="meta-grid"><span class="k">Proposer:</span><span class="v">' + esc(data.proposer) + '</span><span class="k">Quorum:</span><span class="v">' + esc(data.quorum) + '</span><span class="k">Hash:</span><span class="v">' + esc(data.entry_hash) + '</span></div>';
  html += '<div style="margin-top:12px"><strong>Evidence:</strong>';
  data.evidence.forEach(e => { html += '<div class="vote-row"><span class="agent">' + esc(e.type) + '</span><span class="reason">' + esc(e.value) + '</span></div>'; });
  html += '</div>';
  document.getElementById('audit-result').innerHTML = html;
}

async function verify() {
  const res = await fetch('/verify');
  const data = await res.json();
  document.getElementById('audit-result').innerHTML = '<div class="verdict ' + (data.status === 'VERIFIED' ? 'approve' : 'reject') + '">' + esc(data.status) + '</div>' + esc(JSON.stringify(data, null, 2));
}

async function decay() {
  const res = await fetch('/decay', {method: 'POST'});
  const data = await res.json();
  document.getElementById('decay-result').innerHTML = 'Updated: ' + data.updated + ', Archived: ' + data.archived;
}

async function search() {
  const q = document.getElementById('search-query').value;
  if (!q) return alert('Enter search query');
  const res = await fetch('/knowledge/search', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({query: q, limit: 10})});
  const data = await res.json();
  let html = 'Found ' + data.length + ' records:';
  data.forEach(r => {
    html += '<div class="vote-row"><span class="agent">' + esc(r.content.substring(0, 50)) + '...</span><span class="decision ' + r.verdict.toLowerCase() + '">' + esc(r.verdict) + '</span></div>';
  });
  document.getElementById('search-result').innerHTML = html;
}
</script>
</body></html>"""


@app.get("/", response_class=HTMLResponse)
def demo():
    return DEMO_HTML


# ─── Council Endpoint (Minimal Governance Flow) ──────────────────────────────

@app.post("/council/{proposal_id}")
async def run_council(proposal_id: int):
    """Run Evidence Agent + Skeptic Agent review. Returns votes for UI."""
    from agents import evidence_agent, skeptic_agent

    proposal = store.get_proposal(proposal_id)
    if not proposal:
        raise HTTPException(404, "Proposal not found")

    proposal_dict = {
        "content": proposal.content,
        "proposer": proposal.proposer,
        "confidence": proposal.confidence,
        "evidence": [{"type": e.type, "value": e.value} for e in proposal.evidence],
    }

    evidence_vote = await evidence_agent(proposal_dict)
    skeptic_vote = await skeptic_agent(proposal_dict)

    for v in [evidence_vote, skeptic_vote]:
        store.cast_vote(proposal_id, StoreVote(agent=v["agent"], decision=v["decision"], reason=v["reason"]))

    return {
        "proposal_id": proposal_id,
        "decision": "PENDING",
        "votes": [evidence_vote, skeptic_vote],
    }


# ─── Main ────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)