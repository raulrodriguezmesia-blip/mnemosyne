"""Mnemosyne Backend - FastAPI + SQLite."""
import sqlite3, hashlib, json, time
from contextlib import contextmanager
from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel
from typing import List, Optional

DB_PATH = "mnemosyne.db"
app = FastAPI(title="Mnemosyne", version="0.1.0")

class EvidenceItem(BaseModel):
    type: str
    value: str

class MemoryProposal(BaseModel):
    content: str
    proposer: str
    confidence: float = 0.5
    evidence: List[EvidenceItem] = []

class Vote(BaseModel):
    agent: str
    decision: str
    reason: str = ""

def init_db():
    conn = sqlite3.connect(DB_PATH)
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS agents (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT UNIQUE NOT NULL, reputation REAL DEFAULT 1.0, created_at REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS memory_proposals (id INTEGER PRIMARY KEY AUTOINCREMENT, content TEXT NOT NULL, proposer TEXT NOT NULL, confidence REAL DEFAULT 0.5, status TEXT DEFAULT 'PROPOSED', created_at REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS evidence (id INTEGER PRIMARY KEY AUTOINCREMENT, proposal_id INTEGER NOT NULL, type TEXT NOT NULL, value TEXT NOT NULL, FOREIGN KEY (proposal_id) REFERENCES memory_proposals(id));
        CREATE TABLE IF NOT EXISTS votes (id INTEGER PRIMARY KEY AUTOINCREMENT, proposal_id INTEGER NOT NULL, agent TEXT NOT NULL, decision TEXT NOT NULL, reason TEXT DEFAULT '', created_at REAL NOT NULL, FOREIGN KEY (proposal_id) REFERENCES memory_proposals(id));
        CREATE TABLE IF NOT EXISTS knowledge_records (id INTEGER PRIMARY KEY AUTOINCREMENT, proposal_id INTEGER NOT NULL, content TEXT NOT NULL, proposer TEXT NOT NULL, verdict TEXT NOT NULL, quorum TEXT NOT NULL, entry_hash TEXT NOT NULL, prev_hash TEXT NOT NULL, relevance_weight REAL DEFAULT 1.0, last_accessed REAL NOT NULL, created_at REAL NOT NULL, FOREIGN KEY (proposal_id) REFERENCES memory_proposals(id));
        CREATE TABLE IF NOT EXISTS audit_chain (id INTEGER PRIMARY KEY AUTOINCREMENT, record_id INTEGER NOT NULL, action TEXT NOT NULL, actor TEXT NOT NULL, detail TEXT NOT NULL, entry_hash TEXT NOT NULL, prev_hash TEXT NOT NULL, created_at REAL NOT NULL, FOREIGN KEY (record_id) REFERENCES knowledge_records(id));
    """)
    now = time.time()
    for name in ["fraud-agent", "audit-agent", "support-agent", "governance-agent"]:
        conn.execute("INSERT OR IGNORE INTO agents (name, reputation, created_at) VALUES (?,?,?)", (name, 1.0, now))
    conn.commit()
    conn.close()

@contextmanager
def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()

def compute_hash(data, prev_hash):
    canonical = json.dumps(data, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256((canonical + prev_hash).encode()).hexdigest()

def get_last_hash(table):
    with get_db() as conn:
        row = conn.execute(f"SELECT entry_hash FROM {table} ORDER BY id DESC LIMIT 1").fetchone()
        return row["entry_hash"] if row else "0" * 64

@app.on_event("startup")
def startup():
    init_db()

@app.get("/health")
def health():
    return {"status": "ok", "service": "mnemosyne"}

@app.post("/propose")
def propose(proposal: MemoryProposal):
    now = time.time()
    with get_db() as conn:
        cur = conn.execute("INSERT INTO memory_proposals (content, proposer, confidence, created_at) VALUES (?,?,?,?)", (proposal.content, proposal.proposer, proposal.confidence, now))
        pid = cur.lastrowid
        for ev in proposal.evidence:
            conn.execute("INSERT INTO evidence (proposal_id, type, value) VALUES (?,?,?)", (pid, ev.type, ev.value))
    return {"proposal_id": pid, "status": "PROPOSED"}

@app.post("/vote/{proposal_id}")
def vote(proposal_id: int, v: Vote):
    now = time.time()
    with get_db() as conn:
        prop = conn.execute("SELECT * FROM memory_proposals WHERE id=?", (proposal_id,)).fetchone()
        if not prop:
            raise HTTPException(404, "Proposal not found")
        conn.execute("INSERT INTO votes (proposal_id, agent, decision, reason, created_at) VALUES (?,?,?,?,?)", (proposal_id, v.agent, v.decision, v.reason, now))
    return {"status": "VOTED", "agent": v.agent, "decision": v.decision}

@app.post("/verdict/{proposal_id}")
def verdict(proposal_id: int):
    with get_db() as conn:
        prop = conn.execute("SELECT * FROM memory_proposals WHERE id=?", (proposal_id,)).fetchone()
        if not prop:
            raise HTTPException(404, "Proposal not found")
        votes = conn.execute("SELECT * FROM votes WHERE proposal_id=?", (proposal_id,)).fetchall()
        approve_count = sum(1 for v in votes if v["decision"] == "APPROVE")
        total = len(votes)
        if total == 0:
            result = "REVIEW"
        elif approve_count > total / 2:
            result = "APPROVE"
        else:
            result = "REJECT"
        conn.execute("UPDATE memory_proposals SET status=? WHERE id=?", (result, proposal_id))
        entry_hash = ""
        if result == "APPROVE":
            prev_hash = get_last_hash("knowledge_records")
            ev_list = conn.execute("SELECT type, value FROM evidence WHERE proposal_id=?", (proposal_id,)).fetchall()
            data = {"proposal_id": proposal_id, "content": prop["content"], "proposer": prop["proposer"], "verdict": result, "evidence": [{"type": e["type"], "value": e["value"]} for e in ev_list], "votes": [{"agent": v["agent"], "decision": v["decision"]} for v in votes]}
            entry_hash = compute_hash(data, prev_hash)
            now = time.time()
            conn.execute("INSERT INTO knowledge_records (proposal_id, content, proposer, verdict, quorum, entry_hash, prev_hash, last_accessed, created_at) VALUES (?,?,?,?,?,?,?,?,?)", (proposal_id, prop["content"], prop["proposer"], result, f"{approve_count}/{total}", entry_hash, prev_hash, now, now))
            kr_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
            audit_data = {"record_id": kr_id, "action": "PERSIST", "actor": "governance-agent", "detail": f"Memory approved with {approve_count}/{total} votes"}
            audit_hash = compute_hash(audit_data, get_last_hash("audit_chain"))
            conn.execute("INSERT INTO audit_chain (record_id, action, actor, detail, entry_hash, prev_hash, created_at) VALUES (?,?,?,?,?,?,?)", (kr_id, "PERSIST", "governance-agent", audit_data["detail"], audit_hash, get_last_hash("audit_chain"), now))
        vote_list = [{"agent": v["agent"], "decision": v["decision"], "reason": v["reason"]} for v in votes]
        return {"proposal_id": proposal_id, "verdict": result, "votes": vote_list, "quorum": f"{approve_count}/{total}", "entry_hash": entry_hash}

@app.get("/explain/{record_id}")
def explain(record_id: int):
    with get_db() as conn:
        kr = conn.execute("SELECT * FROM knowledge_records WHERE id=?", (record_id,)).fetchone()
        if not kr:
            raise HTTPException(404, "Knowledge record not found")
        prop = conn.execute("SELECT * FROM memory_proposals WHERE id=?", (kr["proposal_id"],)).fetchone()
        votes = conn.execute("SELECT * FROM votes WHERE proposal_id=?", (kr["proposal_id"],)).fetchall()
        ev = conn.execute("SELECT type, value FROM evidence WHERE proposal_id=?", (kr["proposal_id"],)).fetchall()
        return {"record_id": record_id, "content": kr["content"], "proposer": kr["proposer"], "verdict": kr["verdict"], "quorum": kr["quorum"], "evidence": [{"type": e["type"], "value": e["value"]} for e in ev], "votes": [{"agent": v["agent"], "decision": v["decision"], "reason": v["reason"]} for v in votes], "entry_hash": kr["entry_hash"], "prev_hash": kr["prev_hash"], "relevance_weight": kr["relevance_weight"], "created_at": kr["created_at"]}

@app.get("/verify")
def verify():
    with get_db() as conn:
        records = conn.execute("SELECT * FROM knowledge_records ORDER BY id").fetchall()
        if not records:
            return {"status": "EMPTY", "message": "No knowledge records to verify."}
        prev_hash = "0" * 64
        for r in records:
            if r["prev_hash"] != prev_hash:
                return {"status": "TAMPERING DETECTED", "broken_at": r["id"], "expected_prev": prev_hash, "found_prev": r["prev_hash"]}
            data = {"proposal_id": r["proposal_id"], "content": r["content"], "proposer": r["proposer"], "verdict": r["verdict"], "evidence": [], "votes": []}
            ev = conn.execute("SELECT type, value FROM evidence WHERE proposal_id=?", (r["proposal_id"],)).fetchall()
            data["evidence"] = [{"type": e["type"], "value": e["value"]} for e in ev]
            votes = conn.execute("SELECT agent, decision FROM votes WHERE proposal_id=?", (r["proposal_id"],)).fetchall()
            data["votes"] = [{"agent": v["agent"], "decision": v["decision"]} for v in votes]
            recomputed = compute_hash(data, r["prev_hash"])
            if recomputed != r["entry_hash"]:
                return {"status": "TAMPERING DETECTED", "broken_at": r["id"], "expected_hash": recomputed, "found_hash": r["entry_hash"]}
            prev_hash = r["entry_hash"]
        return {"status": "VERIFIED", "records_checked": len(records)}

@app.get("/knowledge")
def list_knowledge():
    with get_db() as conn:
        rows = conn.execute("SELECT id, content, proposer, verdict, quorum, relevance_weight, created_at FROM knowledge_records ORDER BY id").fetchall()
        return [dict(r) for r in rows]

@app.get("/proposals")
def list_proposals():
    with get_db() as conn:
        rows = conn.execute("SELECT * FROM memory_proposals ORDER BY id").fetchall()
        return [dict(r) for r in rows]

# --- Memory Decay ---

HALF_LIFE_HOURS = 24.0
DECAY_THRESHOLD = 0.1

@app.post("/decay")
def apply_decay():
    now = time.time()
    with get_db() as conn:
        records = conn.execute("SELECT id, relevance_weight, last_accessed FROM knowledge_records").fetchall()
        updated = 0
        archived = 0
        for r in records:
            hours_since = (now - r["last_accessed"]) / 3600.0
            new_weight = r["relevance_weight"] * (0.5 ** (hours_since / HALF_LIFE_HOURS))
            if new_weight < DECAY_THRESHOLD:
                new_weight = 0.0
                archived += 1
            conn.execute("UPDATE knowledge_records SET relevance_weight=? WHERE id=?", (new_weight, r["id"]))
            updated += 1
        return {"updated": updated, "archived": archived, "threshold": DECAY_THRESHOLD}

@app.post("/access/{record_id}")
def access_record(record_id: int):
    now = time.time()
    with get_db() as conn:
        conn.execute("UPDATE knowledge_records SET last_accessed=?, relevance_weight=MIN(relevance_weight+0.1, 1.0) WHERE id=?", (now, record_id))
        r = conn.execute("SELECT relevance_weight FROM knowledge_records WHERE id=?", (record_id,)).fetchone()
        if not r:
            raise HTTPException(404, "Record not found")
        return {"record_id": record_id, "relevance_weight": r["relevance_weight"]}

# --- Simple Demo UI ---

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
    <span>Constitutional Council</span><span class="arrow">→</span>
    <span>Forensic Audit</span><span class="arrow">→</span>
    <span>Memory Decay</span>
  </div>
</div>

<div class="container">
  <div class="grid">

    <div class="card">
      <h2>📝 Knowledge Proposal</h2>
      <div class="desc">Submit a knowledge claim with supporting evidence.</div>
      <label>Content</label>
      <textarea id="content" rows="2">Account X is fraudulent.</textarea>
      <div class="row2">
        <div><label>Proposer Agent</label><input id="proposer" value="fraud-agent"></div>
        <div><label>Confidence (0–1)</label><input id="confidence" value="0.9"></div>
      </div>
      <label>Evidence (JSON array)</label>
      <textarea id="evidence" rows="3">[{"type":"chargeback","value":"confirmed"},{"type":"linked_device","value":"detected"},{"type":"suspicious_ip","value":"high score"}]</textarea>
      <button class="btn" onclick="propose()">📝 Submit Proposal</button>
      <div id="proposal-result" class="result"></div>
    </div>

    <div class="card">
      <h2>🏛️ Constitutional Council</h2>
      <div class="desc">Multi-agent consensus before knowledge becomes truth.</div>
      <label>Proposal ID</label>
      <input id="pid" placeholder="Auto-filled after proposal">
      <button class="btn" onclick="vote()">⚖️ Run Council & Vote</button>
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
      <h2>📊 Knowledge Registry</h2>
      <div class="desc">Currently governed knowledge records.</div>
      <button class="btn ghost" onclick="listKnowledge()">📊 List Knowledge</button>
      <div id="knowledge-result" class="result"></div>
    </div>

  </div>
</div>

<div class="footer">
  Mnemosyne v0.1 &nbsp;·&nbsp; <a href="https://github.com/raulrodriguezmesia-blip/mnemosyne">GitHub</a> &nbsp;·&nbsp; ContextCon 2026
</div>

<script>
async function api(m,p,b){const r=await fetch(p,{method:m,headers:{'Content-Type':'application/json'},body:b?JSON.stringify(b):null});return r.json()}
async function propose(){
  const e=JSON.parse(document.getElementById('evidence').value);
  const d=await api('POST','/propose',{content:document.getElementById('content').value,proposer:document.getElementById('proposer').value,confidence:parseFloat(document.getElementById('confidence').value),evidence:e});
  document.getElementById('proposal-result').innerHTML='<div class="result">Proposal <strong>#'+d.proposal_id+'</strong> created — <span class="badge review">'+d.status+'</span></div>';
  document.getElementById('pid').value=d.proposal_id;
}
async function vote(){
  const pid=document.getElementById('pid').value;
  const votes=[{agent:'fraud-agent',decision:'APPROVE',reason:'Fraud signals found'},{agent:'audit-agent',decision:'APPROVE',reason:'Evidence complete'},{agent:'support-agent',decision:'REJECT',reason:'No customer evidence'}];
  for(const v of votes) await api('POST','/vote/'+pid,v);
  const d=await api('POST','/verdict/'+pid);
  const cls=d.verdict==='APPROVE'?'approve':d.verdict==='REJECT'?'reject':'review';
  const icon=d.verdict==='APPROVE'?'✅':d.verdict==='REJECT'?'❌':'⏸';
  let h='<div class="verdict '+cls+'">'+icon+' '+d.verdict+'</div>';
  h+='<div style="font-size:12px;color:var(--muted);margin-bottom:8px">Consensus: '+d.quorum+' · Quorum threshold: &gt;50%</div>';
  d.votes.forEach(v=>{
    const vc=v.decision==='APPROVE'?'approve':'reject';
    const vi=v.decision==='APPROVE'?'✅':'❌';
    h+='<div class="vote-row"><span class="icon">'+vi+'</span><span class="agent">'+v.agent+'</span><span class="decision '+vc+'">'+v.decision+'</span><span class="reason">'+v.reason+'</span></div>';
  });
  if(d.entry_hash) h+='<div class="hash">🔗 '+d.entry_hash+'</div>';
  document.getElementById('vote-result').innerHTML=h;
}
async function explain(){
  const rid=document.getElementById('rid').value;
  const d=await api('GET','/explain/'+rid);
  const cls=d.verdict==='APPROVE'?'approve':'reject';
  const icon=d.verdict==='APPROVE'?'✅':'❌';
  let h='<div class="verdict '+cls+'">'+icon+' '+d.verdict+' <span class="badge '+cls+'">'+d.quorum+' quorum</span></div>';
  h+='<div class="meta-grid">';
  h+='<span class="k">Content</span><span class="v">'+d.content+'</span>';
  h+='<span class="k">Proposer</span><span class="v">'+d.proposer+'</span>';
  h+='<span class="k">Evidence</span><span class="v">'+d.evidence.map(e=>e.type+': '+e.value).join('<br>')+'</span>';
  h+='</div>';
  h+='<div style="margin-top:10px">';
  d.votes.forEach(v=>{const vc=v.decision==='APPROVE'?'approve':'reject';const vi=v.decision==='APPROVE'?'✅':'❌';h+='<div class="vote-row"><span class="icon">'+vi+'</span><span class="agent">'+v.agent+'</span><span class="decision '+vc+'">'+v.decision+'</span></div>';});
  h+='</div>';
  h+='<div class="hash">🔗 '+d.entry_hash+'</div>';
  document.getElementById('audit-result').innerHTML=h;
}
async function verify(){
  const d=await api('GET','/verify');
  const cls=d.status==='VERIFIED'?'approve':d.status==='TAMPERING DETECTED'?'reject':'review';
  const icon=d.status==='VERIFIED'?'✅':d.status==='TAMPERING DETECTED'?'🚨':'📋';
  document.getElementById('audit-result').innerHTML='<div class="verdict '+cls+'">'+icon+' '+d.status+'</div><div style="font-size:12px;color:var(--muted)">Records verified: '+(d.records_checked||0)+'</div>';
}
async function decay(){
  const d=await api('POST','/decay');
  document.getElementById('decay-result').innerHTML='<div class="result"><strong>'+d.updated+'</strong> memories updated · <strong>'+d.archived+'</strong> archived · threshold: '+d.threshold+'</div>';
}
async function listKnowledge(){
  const d=await api('GET','/knowledge');
  if(!d.length){document.getElementById('knowledge-result').innerHTML='<div style="color:var(--dim);font-size:12px">No knowledge records yet. Propose and approve one first.</div>';return;}
  let h='';
  d.forEach(r=>{const cls=r.verdict==='APPROVE'?'approve':'reject';h+='<div style="padding:10px 12px;background:var(--card2);border-radius:10px;margin:6px 0;font-size:12px"><span class="badge '+cls+'">'+r.verdict+'</span> &nbsp;<strong>'+r.content+'</strong><br><span style="color:var(--dim)">by '+r.proposer+' · weight: '+r.relevance_weight+'</span></div>';});
  document.getElementById('knowledge-result').innerHTML=h;
}
</script>
</body></html>"""

@app.get("/", response_class=HTMLResponse)
def demo_ui():
    return HTMLResponse(content=DEMO_HTML)

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)


