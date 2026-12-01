"""Tests for the ContextStore abstraction and SQLiteContextStore implementation."""
import sys, os, tempfile
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from context_store import (
    SQLiteContextStore,
    MemoryProposal,
    EvidenceItem,
    Vote,
)


@pytest.fixture
def store():
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    s = SQLiteContextStore(path)
    s.init()
    yield s
    try:
        os.remove(path)
    except OSError:
        pass


def test_store_initializes(store):
    assert store.list_proposals() == []
    assert store.list_shared() == []


def test_add_private_memory(store):
    pid = store.add_private_memory(
        MemoryProposal(
            content="User 1 is fraudulent.",
            proposer="fraud-agent",
            confidence=0.9,
            evidence=[EvidenceItem("chargeback", "confirmed")],
        )
    )
    assert pid > 0
    prop = store.get_proposal(pid)
    assert prop is not None
    assert prop.content == "User 1 is fraudulent."
    assert len(prop.evidence) == 1


def test_votes_are_recorded(store):
    pid = store.add_private_memory(MemoryProposal(content="claim", proposer="a"))
    store.cast_vote(pid, Vote("evidence-agent", "APPROVE", "ok"))
    store.cast_vote(pid, Vote("skeptic-agent", "REJECT", "no"))
    votes = store.get_votes(pid)
    assert len(votes) == 2
    assert {v.decision for v in votes} == {"APPROVE", "REJECT"}


def test_verdict_approve_creates_shared_record(store):
    pid = store.add_private_memory(
        MemoryProposal(
            content="Chargeback pattern.",
            proposer="fraud-agent",
            evidence=[EvidenceItem("chargeback", "confirmed")],
        )
    )
    store.cast_vote(pid, Vote("evidence-agent", "APPROVE", "ok"))
    store.cast_vote(pid, Vote("skeptic-agent", "APPROVE", "ok"))
    record = store.finalize_verdict(pid)
    assert record.verdict == "APPROVE"
    assert record.quorum == "2/2"
    assert len(record.entry_hash) == 64
    shared = store.list_shared()
    assert len(shared) == 1
    assert shared[0].verdict == "APPROVE"


def test_verdict_reject_does_not_leave_approve(store):
    pid = store.add_private_memory(MemoryProposal(content="claim", proposer="a"))
    store.cast_vote(pid, Vote("evidence-agent", "REJECT", "no evidence"))
    store.cast_vote(pid, Vote("skeptic-agent", "REJECT", "no evidence"))
    record = store.finalize_verdict(pid)
    assert record.verdict == "REJECT"


def test_hash_chain_verifies(store):
    for i in range(3):
        pid = store.add_private_memory(MemoryProposal(content=f"claim {i}", proposer="a"))
        store.cast_vote(pid, Vote("evidence-agent", "APPROVE", "ok"))
        store.cast_vote(pid, Vote("skeptic-agent", "APPROVE", "ok"))
        store.finalize_verdict(pid)
    result = store.verify_chain()
    assert result["status"] == "VERIFIED"
    assert result["records_checked"] == 3


def test_search_shared(store):
    pid = store.add_private_memory(MemoryProposal(content="chargeback fraud detected", proposer="a"))
    store.cast_vote(pid, Vote("evidence-agent", "APPROVE", "ok"))
    store.cast_vote(pid, Vote("skeptic-agent", "APPROVE", "ok"))
    store.finalize_verdict(pid)
    results = store.search_shared("chargeback")
    assert len(results) == 1
    assert store.search_shared("nonexistent") == []


def test_decision_trace(store):
    pid = store.add_private_memory(
        MemoryProposal(
            content="claim",
            proposer="a",
            evidence=[EvidenceItem("x", "y")],
        )
    )
    store.cast_vote(pid, Vote("evidence-agent", "APPROVE", "ok"))
    store.cast_vote(pid, Vote("skeptic-agent", "APPROVE", "ok"))
    store.finalize_verdict(pid)
    trace = store.create_decision_trace(pid)
    assert trace.verdict == "APPROVE"
    assert len(trace.votes) == 2
    assert len(trace.evidence) == 1


def test_artifacts(store):
    pid = store.add_private_memory(MemoryProposal(content="claim", proposer="a"))
    store.cast_vote(pid, Vote("evidence-agent", "APPROVE", "ok"))
    store.cast_vote(pid, Vote("skeptic-agent", "APPROVE", "ok"))
    record = store.finalize_verdict(pid)
    aid = store.store_artifact(record.id, "report", {"summary": "ok"})
    artifact = store.get_artifact(aid)
    assert artifact["artifact_type"] == "report"
    assert artifact["payload"]["summary"] == "ok"


def test_decay(store):
    pid = store.add_private_memory(MemoryProposal(content="claim", proposer="a"))
    store.cast_vote(pid, Vote("evidence-agent", "APPROVE", "ok"))
    store.cast_vote(pid, Vote("skeptic-agent", "APPROVE", "ok"))
    store.finalize_verdict(pid)
    result = store.apply_decay()
    assert result["updated"] == 1


def test_access_boosts_weight(store):
    pid = store.add_private_memory(MemoryProposal(content="claim", proposer="a"))
    store.cast_vote(pid, Vote("evidence-agent", "APPROVE", "ok"))
    store.cast_vote(pid, Vote("skeptic-agent", "APPROVE", "ok"))
    record = store.finalize_verdict(pid)
    weight = store.access_record(record.id)
    assert 0.0 <= weight <= 1.0


def test_meko_store_is_placeholder():
    from context_store import MekoContextStore
    with pytest.raises(NotImplementedError):
        MekoContextStore("endpoint", "datapack", "key")