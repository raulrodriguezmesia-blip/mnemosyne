"""Mnemosyne ContextStore Abstraction - SQLite / Meko pluggable.

Governance logic depends only on ContextStore. Shared memory (post-APPROVE)
is separated from private proposals and REJECT/REVIEW decisions.
"""
from __future__ import annotations
import json
import sqlite3
import time
import hashlib
import re
from contextlib import contextmanager
from dataclasses import dataclass, asdict
from typing import Protocol, List, Optional, Any, Dict
from pathlib import Path

VALID_DECISIONS = {"APPROVE", "REJECT"}
TERMINAL_STATUSES = {"APPROVE", "REJECT", "REVIEW"}


# ─── Data Models ────────────────────────────────────────────────────────────

@dataclass
class EvidenceItem:
    type: str
    value: str


@dataclass
class MemoryProposal:
    content: str
    proposer: str
    confidence: float = 0.5
    evidence: List[EvidenceItem] = None
    metadata: Dict[str, Any] = None
    status: str = "PROPOSED"

    def __post_init__(self):
        self.evidence = self.evidence or []
        self.metadata = self.metadata or {}
        self.status = self.status or "PROPOSED"


@dataclass
class Vote:
    agent: str
    decision: str  # APPROVE | REJECT
    reason: str = ""


@dataclass
class KnowledgeRecord:
    id: int
    proposal_id: int
    content: str
    proposer: str
    verdict: str
    quorum: str
    entry_hash: str
    prev_hash: str
    relevance_weight: float
    last_accessed: float
    created_at: float


@dataclass
class AuditEntry:
    record_id: int
    action: str
    actor: str
    detail: str
    entry_hash: str
    prev_hash: str
    created_at: float


@dataclass
class DecisionTrace:
    proposal_id: int
    record_id: Optional[int]
    content: str
    proposer: str
    verdict: str
    quorum: str
    evidence: List[EvidenceItem]
    votes: List[Vote]
    entry_hash: Optional[str]
    prev_hash: Optional[str]
    created_at: float


# ─── Protocol ───────────────────────────────────────────────────────────────

class ContextStore(Protocol):
    """Abstraction over private → shared memory promotion pipeline."""

    def init(self) -> None: ...

    def add_private_memory(self, proposal: MemoryProposal) -> int: ...
    def get_proposal(self, proposal_id: int) -> Optional[MemoryProposal]: ...
    def list_proposals(self) -> List[MemoryProposal]: ...

    def cast_vote(self, proposal_id: int, vote: Vote) -> None: ...
    def get_votes(self, proposal_id: int) -> List[Vote]: ...

    def finalize_verdict(self, proposal_id: int) -> KnowledgeRecord: ...
    def promote_to_shared(self, record: KnowledgeRecord) -> int: ...

    def search_shared(self, query: str, limit: int = 10) -> List[KnowledgeRecord]: ...
    def get_record(self, record_id: int) -> Optional[KnowledgeRecord]: ...
    def list_shared(self) -> List[KnowledgeRecord]: ...

    def store_artifact(self, record_id: int, artifact_type: str, payload: Dict) -> int: ...
    def get_artifact(self, artifact_id: int) -> Optional[Dict]: ...
    def create_decision_trace(self, proposal_id: int) -> DecisionTrace: ...

    def verify_chain(self) -> Dict[str, Any]: ...

    def apply_decay(self, half_life_hours: float = 24.0, threshold: float = 0.1) -> Dict[str, int]: ...
    def access_record(self, record_id: int) -> float: ...


# ─── Hashing utilities ──────────────────────────────────────────────────────

def compute_hash(data: Dict[str, Any], prev_hash: str) -> str:
    canonical = json.dumps(data, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256((canonical + prev_hash).encode()).hexdigest()


def escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


# ─── SQLite Implementation (Development / Temporal) ────────────────────────

DEFAULT_DB = "mnemosyne.db"


class SQLiteContextStore:
    def __init__(self, db_path: str = DEFAULT_DB):
        self.db_path = db_path

    @contextmanager
    def _conn(self):
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def init(self) -> None:
        with self._conn() as conn:
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS agents (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT UNIQUE NOT NULL,
                    reputation REAL DEFAULT 1.0,
                    created_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS memory_proposals (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    content TEXT NOT NULL,
                    proposer TEXT NOT NULL,
                    confidence REAL DEFAULT 0.5,
                    status TEXT DEFAULT 'PROPOSED',
                    metadata TEXT DEFAULT '{}',
                    created_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS evidence (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    proposal_id INTEGER NOT NULL,
                    type TEXT NOT NULL,
                    value TEXT NOT NULL,
                    FOREIGN KEY (proposal_id) REFERENCES memory_proposals(id)
                );
                CREATE TABLE IF NOT EXISTS votes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    proposal_id INTEGER NOT NULL,
                    agent TEXT NOT NULL,
                    decision TEXT NOT NULL,
                    reason TEXT DEFAULT '',
                    created_at REAL NOT NULL,
                    FOREIGN KEY (proposal_id) REFERENCES memory_proposals(id)
                );
                CREATE TABLE IF NOT EXISTS knowledge_records (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    proposal_id INTEGER NOT NULL,
                    content TEXT NOT NULL,
                    proposer TEXT NOT NULL,
                    verdict TEXT NOT NULL,
                    quorum TEXT NOT NULL,
                    entry_hash TEXT NOT NULL,
                    prev_hash TEXT NOT NULL,
                    relevance_weight REAL DEFAULT 1.0,
                    last_accessed REAL NOT NULL,
                    created_at REAL NOT NULL,
                    FOREIGN KEY (proposal_id) REFERENCES memory_proposals(id)
                );
                CREATE TABLE IF NOT EXISTS audit_chain (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    record_id INTEGER NOT NULL,
                    action TEXT NOT NULL,
                    actor TEXT NOT NULL,
                    detail TEXT NOT NULL,
                    entry_hash TEXT NOT NULL,
                    prev_hash TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    FOREIGN KEY (record_id) REFERENCES knowledge_records(id)
                );
                CREATE TABLE IF NOT EXISTS artifacts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    record_id INTEGER NOT NULL,
                    artifact_type TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    FOREIGN KEY (record_id) REFERENCES knowledge_records(id)
                );
            """)
            # Migration: add 'metadata' column to memory_proposals if missing (existing DBs)
            cols = [row[1] for row in conn.execute("PRAGMA table_info(memory_proposals)").fetchall()]
            if "metadata" not in cols:
                conn.execute("ALTER TABLE memory_proposals ADD COLUMN metadata TEXT DEFAULT '{}'")
            now = time.time()
            for name in ["evidence-agent", "skeptic-agent", "governance-agent"]:
                conn.execute(
                    "INSERT OR IGNORE INTO agents (name, reputation, created_at) VALUES (?,?,?)",
                    (name, 1.0, now),
                )

    # ─── Private memory ──────────────────────────────────────────────────

    def add_private_memory(self, proposal: MemoryProposal) -> int:
        now = time.time()
        with self._conn() as conn:
            cur = conn.execute(
                "INSERT INTO memory_proposals (content, proposer, confidence, status, metadata, created_at) VALUES (?,?,?,?,?,?)",
                (proposal.content, proposal.proposer, proposal.confidence, "PROPOSED", json.dumps(proposal.metadata), now),
            )
            pid = cur.lastrowid
            for ev in proposal.evidence:
                conn.execute("INSERT INTO evidence (proposal_id, type, value) VALUES (?,?,?)", (pid, ev.type, ev.value))
        return pid

    def get_proposal(self, proposal_id: int) -> Optional[MemoryProposal]:
        with self._conn() as conn:
            row = conn.execute("SELECT * FROM memory_proposals WHERE id=?", (proposal_id,)).fetchone()
            if not row:
                return None
            ev_rows = conn.execute("SELECT type, value FROM evidence WHERE proposal_id=?", (proposal_id,)).fetchall()
            return MemoryProposal(
                content=row["content"],
                proposer=row["proposer"],
                confidence=row["confidence"],
                evidence=[EvidenceItem(e["type"], e["value"]) for e in ev_rows],
                metadata=json.loads(row["metadata"] or "{}"),
                status=row["status"],
            )

    def list_proposals(self) -> List[MemoryProposal]:
        with self._conn() as conn:
            rows = conn.execute("SELECT * FROM memory_proposals ORDER BY id").fetchall()
            result = []
            for row in rows:
                ev_rows = conn.execute("SELECT type, value FROM evidence WHERE proposal_id=?", (row["id"],)).fetchall()
                result.append(
                    MemoryProposal(
                        content=row["content"],
                        proposer=row["proposer"],
                        confidence=row["confidence"],
                        evidence=[EvidenceItem(e["type"], e["value"]) for e in ev_rows],
                        metadata=json.loads(row["metadata"] or "{}"),
                        status=row["status"],
                    )
                )
            return result

    # ─── Governance ──────────────────────────────────────────────────────

    def cast_vote(self, proposal_id: int, vote: Vote) -> None:
        prop = self.get_proposal(proposal_id)
        if not prop:
            raise ValueError(f"Proposal {proposal_id} not found")
        if prop.status in TERMINAL_STATUSES:
            raise ValueError("Proposal already finalized; cannot vote")
        if vote.decision not in VALID_DECISIONS:
            raise ValueError(f"Invalid decision: {vote.decision}")
        with self._conn() as conn:
            # Check if agent already voted
            existing = conn.execute(
                "SELECT id FROM votes WHERE proposal_id=? AND agent=?",
                (proposal_id, vote.agent),
            ).fetchone()
            if existing:
                raise ValueError(f"Agent {vote.agent} has already voted on this proposal")
            conn.execute(
                "INSERT INTO votes (proposal_id, agent, decision, reason, created_at) VALUES (?,?,?,?,?)",
                (proposal_id, vote.agent, vote.decision, vote.reason, time.time()),
            )
            # Ensure unique index exists (idempotent)
            conn.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS idx_votes_proposal_agent ON votes (proposal_id, agent)",
            )

    def get_votes(self, proposal_id: int) -> List[Vote]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT agent, decision, reason FROM votes WHERE proposal_id=?",
                (proposal_id,),
            ).fetchall()
            return [Vote(r["agent"], r["decision"], r["reason"]) for r in rows]

    # ─── Decision + Promotion ────────────────────────────────────────────

    def finalize_verdict(self, proposal_id: int) -> KnowledgeRecord:
        prop = self.get_proposal(proposal_id)
        if not prop:
            raise ValueError(f"Proposal {proposal_id} not found")
        if prop.status in TERMINAL_STATUSES:
            # Idempotent: already finalized
            with self._conn() as conn:
                kr = conn.execute(
                    "SELECT * FROM knowledge_records WHERE proposal_id=?", (proposal_id,)
                ).fetchone()
            if kr:
                return KnowledgeRecord(
                    id=kr["id"], proposal_id=kr["proposal_id"], content=kr["content"], proposer=kr["proposer"],
                    verdict=kr["verdict"], quorum=kr["quorum"], entry_hash=kr["entry_hash"], prev_hash=kr["prev_hash"],
                    relevance_weight=kr["relevance_weight"], last_accessed=kr["last_accessed"], created_at=kr["created_at"],
                )
            raise ValueError("Finalized proposal has no shared knowledge record")

        votes = self.get_votes(proposal_id)
        approve_count = sum(1 for v in votes if v.decision == "APPROVE")
        total = len(votes)
        if total == 0:
            verdict = "REVIEW"
        elif approve_count > total / 2:
            verdict = "APPROVE"
        else:
            verdict = "REJECT"

        now = time.time()
        with self._conn() as conn:
            # Persist decision status on proposal (terminal state)
            conn.execute("UPDATE memory_proposals SET status=? WHERE id=?", (verdict, proposal_id))

            if verdict == "APPROVE":
                prev_hash = self._get_last_hash(conn, "knowledge_records")
                ev_list = conn.execute("SELECT type, value FROM evidence WHERE proposal_id=?", (proposal_id,)).fetchall()
                evidence_data = [{"type": e["type"], "value": e["value"]} for e in ev_list]
                vote_data = [{"agent": v.agent, "decision": v.decision, "reason": v.reason} for v in votes]
                data = {
                    "proposal_id": proposal_id,
                    "content": prop.content,
                    "proposer": prop.proposer,
                    "confidence": prop.confidence,
                    "status": "APPROVE",
                    "verdict": verdict,
                    "quorum": f"{approve_count}/{total}",
                    "evidence": evidence_data,
                    "votes": vote_data,
                    "created_at": now,
                }
                entry_hash = compute_hash(data, prev_hash)
                conn.execute(
                    """INSERT INTO knowledge_records
                       (proposal_id, content, proposer, verdict, quorum, entry_hash, prev_hash, relevance_weight, last_accessed, created_at)
                       VALUES (?,?,?,?,?,?,?,?,?,?)""",
                    (proposal_id, prop.content, prop.proposer, verdict, f"{approve_count}/{total}", entry_hash, prev_hash, 1.0, now, now),
                )
                kr_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
                audit_data = {"record_id": kr_id, "action": "PERSIST", "actor": "governance-agent", "detail": f"Memory approved with {approve_count}/{total} votes"}
                audit_hash = compute_hash(audit_data, self._get_last_hash(conn, "audit_chain"))
                conn.execute(
                    "INSERT INTO audit_chain (record_id, action, actor, detail, entry_hash, prev_hash, created_at) VALUES (?,?,?,?,?,?,?)",
                    (kr_id, "PERSIST", "governance-agent", audit_data["detail"], audit_hash, self._get_last_hash(conn, "audit_chain"), now),
                )
                return KnowledgeRecord(
                    id=kr_id, proposal_id=proposal_id, content=prop.content, proposer=prop.proposer,
                    verdict=verdict, quorum=f"{approve_count}/{total}", entry_hash=entry_hash, prev_hash=prev_hash,
                    relevance_weight=1.0, last_accessed=now, created_at=now,
                )
            # REJECT / REVIEW: no shared memory record persisted; decision stored on proposal
            return KnowledgeRecord(
                id=-1, proposal_id=proposal_id, content=prop.content, proposer=prop.proposer,
                verdict=verdict, quorum=f"{approve_count}/{total}", entry_hash="", prev_hash="",
                relevance_weight=0.0, last_accessed=now, created_at=now,
            )

    def promote_to_shared(self, record: KnowledgeRecord) -> int:
        # Shared memory write happens inside finalize_verdict for APPROVE.
        # For non-approved records this is a no-op.
        if record.verdict != "APPROVE":
            return -1
        return record.id

    # ─── Shared memory ───────────────────────────────────────────────────

    def search_shared(self, query: str, limit: int = 10) -> List[KnowledgeRecord]:
        q = escape_like(query)
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT * FROM knowledge_records WHERE verdict='APPROVE' AND content LIKE ? ORDER BY relevance_weight DESC LIMIT ?",
                (f"%{q}%", limit),
            ).fetchall()
            return [self._row_to_record(r) for r in rows]

    def get_record(self, record_id: int) -> Optional[KnowledgeRecord]:
        with self._conn() as conn:
            row = conn.execute("SELECT * FROM knowledge_records WHERE id=?", (record_id,)).fetchone()
            return self._row_to_record(row) if row else None

    def list_shared(self) -> List[KnowledgeRecord]:
        with self._conn() as conn:
            rows = conn.execute("SELECT * FROM knowledge_records WHERE verdict='APPROVE' ORDER BY id").fetchall()
            return [self._row_to_record(r) for r in rows]

    # ─── Artifacts & Traces ──────────────────────────────────────────────

    def store_artifact(self, record_id: int, artifact_type: str, payload: Dict) -> int:
        now = time.time()
        with self._conn() as conn:
            cur = conn.execute(
                "INSERT INTO artifacts (record_id, artifact_type, payload, created_at) VALUES (?,?,?,?)",
                (record_id, artifact_type, json.dumps(payload), now),
            )
            return cur.lastrowid

    def get_artifact(self, artifact_id: int) -> Optional[Dict]:
        with self._conn() as conn:
            row = conn.execute("SELECT artifact_type, payload FROM artifacts WHERE id=?", (artifact_id,)).fetchone()
            if not row:
                return None
            return {"artifact_type": row["artifact_type"], "payload": json.loads(row["payload"])}

    def create_decision_trace(self, proposal_id: int) -> DecisionTrace:
        with self._conn() as conn:
            prop = self.get_proposal(proposal_id)
            if not prop:
                raise ValueError(f"Proposal {proposal_id} not found")
            kr_row = conn.execute(
                "SELECT * FROM knowledge_records WHERE proposal_id=?", (proposal_id,)
            ).fetchone()
            if not kr_row or kr_row["verdict"] != "APPROVE":
                return DecisionTrace(
                    proposal_id=proposal_id,
                    record_id=None,
                    content=prop.content,
                    proposer=prop.proposer,
                    verdict=prop.status,
                    quorum="0/0",
                    evidence=[],
                    votes=[],
                    entry_hash=None,
                    prev_hash=None,
                    created_at=prop.created_at,
                )
            ev_rows = conn.execute("SELECT type, value FROM evidence WHERE proposal_id=?", (proposal_id,)).fetchall()
            vote_rows = conn.execute("SELECT agent, decision, reason FROM votes WHERE proposal_id=?", (proposal_id,)).fetchall()
            return DecisionTrace(
                proposal_id=proposal_id,
                record_id=kr_row["id"],
                content=kr_row["content"],
                proposer=prop.proposer,
                verdict=kr_row["verdict"],
                quorum=kr_row["quorum"],
                evidence=[EvidenceItem(e["type"], e["value"]) for e in ev_rows],
                votes=[Vote(v["agent"], v["decision"], v["reason"]) for v in vote_rows],
                entry_hash=kr_row["entry_hash"] if kr_row["entry_hash"] else None,
                prev_hash=kr_row["prev_hash"] if kr_row["prev_hash"] else None,
                created_at=kr_row["created_at"],
            )

    # ─── Verification ────────────────────────────────────────────────────

    def verify_chain(self) -> Dict[str, Any]:
        with self._conn() as conn:
            records = conn.execute("SELECT * FROM knowledge_records ORDER BY id").fetchall()
            if not records:
                return {"status": "EMPTY", "message": "No knowledge records to verify."}
            prev_hash = "0" * 64
            for r in records:
                if r["prev_hash"] != prev_hash:
                    return {"status": "TAMPERING DETECTED", "broken_at": r["id"], "expected_prev": prev_hash, "found_prev": r["prev_hash"]}
                ev = conn.execute("SELECT type, value FROM evidence WHERE proposal_id=?", (r["proposal_id"],)).fetchall()
                votes = conn.execute("SELECT agent, decision, reason FROM votes WHERE proposal_id=?", (r["proposal_id"],)).fetchall()
                data = {
                    "proposal_id": r["proposal_id"],
                    "content": r["content"],
                    "proposer": r["proposer"],
                    "confidence": self._get_proposal_confidence(conn, r["proposal_id"]),
                    "status": self._get_proposal_status(conn, r["proposal_id"]),
                    "verdict": r["verdict"],
                    "quorum": r["quorum"],
                    "evidence": [{"type": e["type"], "value": e["value"]} for e in ev],
                    "votes": [{"agent": v["agent"], "decision": v["decision"], "reason": v["reason"]} for v in votes],
                    "created_at": r["created_at"],
                }
                recomputed = compute_hash(data, r["prev_hash"])
                if recomputed != r["entry_hash"]:
                    return {"status": "TAMPERING DETECTED", "broken_at": r["id"], "expected_hash": recomputed, "found_hash": r["entry_hash"]}
                prev_hash = r["entry_hash"]
            return {"status": "VERIFIED", "records_checked": len(records)}

    # ─── Lifecycle ───────────────────────────────────────────────────────

    def apply_decay(self, half_life_hours: float = 24.0, threshold: float = 0.1) -> Dict[str, int]:
        now = time.time()
        with self._conn() as conn:
            records = conn.execute("SELECT id, relevance_weight, last_accessed FROM knowledge_records").fetchall()
            updated = 0
            archived = 0
            for r in records:
                hours_since = (now - r["last_accessed"]) / 3600.0
                new_weight = r["relevance_weight"] * (0.5 ** (hours_since / half_life_hours))
                if new_weight < threshold:
                    new_weight = 0.0
                    archived += 1
                conn.execute("UPDATE knowledge_records SET relevance_weight=?, last_accessed=? WHERE id=?", (new_weight, now, r["id"]))
                updated += 1
            return {"updated": updated, "archived": archived, "threshold": threshold}

    def access_record(self, record_id: int) -> float:
        now = time.time()
        with self._conn() as conn:
            conn.execute("UPDATE knowledge_records SET last_accessed=?, relevance_weight=MIN(relevance_weight+0.1, 1.0) WHERE id=?", (now, record_id))
            row = conn.execute("SELECT relevance_weight FROM knowledge_records WHERE id=?", (record_id,)).fetchone()
            if not row:
                raise ValueError(f"Record {record_id} not found")
            return row["relevance_weight"]

    # ─── Helpers ─────────────────────────────────────────────────────────

    def _get_last_hash(self, conn, table: str) -> str:
        row = conn.execute(f"SELECT entry_hash FROM {table} ORDER BY id DESC LIMIT 1").fetchone()
        return row["entry_hash"] if row else "0" * 64

    def _get_proposal_confidence(self, conn, proposal_id: int) -> float:
        row = conn.execute("SELECT confidence FROM memory_proposals WHERE id=?", (proposal_id,)).fetchone()
        return float(row["confidence"]) if row else 0.0

    def _get_proposal_status(self, conn, proposal_id: int) -> str:
        row = conn.execute("SELECT status FROM memory_proposals WHERE id=?", (proposal_id,)).fetchone()
        return row["status"] if row else "PROPOSED"

    def _row_to_record(self, row) -> KnowledgeRecord:
        return KnowledgeRecord(
            id=row["id"],
            proposal_id=row["proposal_id"],
            content=row["content"],
            proposer=row["proposer"],
            verdict=row["verdict"],
            quorum=row["quorum"],
            entry_hash=row["entry_hash"],
            prev_hash=row["prev_hash"],
            relevance_weight=row["relevance_weight"],
            last_accessed=row["last_accessed"],
            created_at=row["created_at"],
        )


# ─── Future: MekoContextStore (placeholder) ────────────────────────────────

class MekoContextStore:
    """Meko-backed ContextStore — to be implemented when MCP access is available.

    Expected to wrap Meko's `memory_add`, `memory_promote`, `memory_search`,
    `artifact_put`, `artifact_get`, `datapack_create`, `conversation_*` APIs.
    """
    def __init__(self, mcp_endpoint: str, datapack_id: str, api_key: str):
        raise NotImplementedError("MekoContextStore pending MCP integration")

    def init(self) -> None: ...
    def add_private_memory(self, proposal: MemoryProposal) -> int: ...
    def get_proposal(self, proposal_id: int) -> Optional[MemoryProposal]: ...
    def list_proposals(self) -> List[MemoryProposal]: ...
    def cast_vote(self, proposal_id: int, vote: Vote) -> None: ...
    def get_votes(self, proposal_id: int) -> List[Vote]: ...
    def finalize_verdict(self, proposal_id: int) -> KnowledgeRecord: ...
    def promote_to_shared(self, record: KnowledgeRecord) -> int: ...
    def search_shared(self, query: str, limit: int = 10) -> List[KnowledgeRecord]: ...
    def get_record(self, record_id: int) -> Optional[KnowledgeRecord]: ...
    def list_shared(self) -> List[KnowledgeRecord]: ...
    def store_artifact(self, record_id: int, artifact_type: str, payload: Dict) -> int: ...
    def get_artifact(self, artifact_id: int) -> Optional[Dict]: ...
    def create_decision_trace(self, proposal_id: int) -> DecisionTrace: ...
    def verify_chain(self) -> Dict[str, Any]: ...
    def apply_decay(self, half_life_hours: float = 24.0, threshold: float = 0.1) -> Dict[str, int]: ...
    def access_record(self, record_id: int) -> float: ...
