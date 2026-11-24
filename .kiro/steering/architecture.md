# Mnemosyne — Requirements Specification

## Core Principle

**No memory becomes shared truth without multi-agent consensus and verifiable evidence.**

## Design Goals

1. **Governed persistence** — every memory proposed by an agent passes through a constitution council before being written to Meko.
2. **Verifiable evidence** — every persisted memory carries a hash-linked trail of proposal, votes, and supporting evidence.
3. **Memory decay** — unused memories lose relevance weight over time and are eventually archived.
4. **Forensic auditability** — any memory can be explained: who proposed it, what evidence backed it, who approved it, when.
5. **Anti-poisoning** — a single agent cannot inject false knowledge into the shared memory.

## Primary User Story

> As a system architect building multi-agent systems,
> I want shared memory to be governed by consensus,
> so that no single agent can poison the knowledge base.

## Functional Requirements

### Memory Proposal
- An agent proposes a memory (fact, pattern, decision) to the council.
- The proposal includes: content, source agent, confidence score, evidence references.

### Constitution Council
- **Evidence Agent**: searches Meko for supporting proof.
- **Skeptic Agent**: attempts to refute the proposal.
- **Auditor Agent**: generates human-readable explanation.
- **Supervisor Agent**: weighs votes by agent reputation, emits verdict (APPROVE / REJECT / REVIEW).

### Persistence (only if APPROVE)
- Write to Meko via memory_add with metadata: proposer, voters, evidence, timestamp.
- Compute entry_hash = sha256(canonical_json(proposal + votes + evidence) + prev_hash).
- Store in local ledger for tamper detection.

### Memory Decay
- Memories have a relevance_weight that decays over time if not accessed.
- Below threshold → archived (not deleted, still auditable).

### Forensic Audit
- `mnemosyne explain <memory_id>`: who proposed, what evidence, who voted, verdict, chain status.
- `mnemosyne verify`: recompute all hashes, detect tampering.

### Kiro Integration
- Specs, steering, hooks, Crew, MCP, PBT are first-class.

## Non-Goals
- Mnemosyne is not an LLM.
- Mnemosyne does not generate memories; it governs them.
- Mnemosyne does not replace Meko; it sits in front of it.

## Acceptance Criteria (MVP)
- A proposed memory is rejected when evidence is insufficient.
- A proposed memory is approved when consensus is reached.
- Every approved memory has a verifiable evidence chain.
- Tampering with any memory breaks chain verification.
- Memory decay reduces weight of unused memories.
- Property-based tests cover all invariants.
filePath">
C:\Users\Administrador\Documents\GitHub\mnemosyne\.kiro\specs\requirements.md