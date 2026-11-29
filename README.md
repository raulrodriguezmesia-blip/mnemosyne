# Mnemosyne — Governed Knowledge Infrastructure for Agent Societies

> **Agents can share memory. But who governs what becomes truth?**

[![Memory Governance](https://img.shields.io/badge/Layer-Memory_Governance-f59e0b?style=for-the-badge)](https://github.com/raulrodriguezmesia-blip/mnemosyne)
[![Mnemosyne](https://img.shields.io/badge/Project-Mnemosyne-5f4a1e?style=for-the-badge)](https://github.com/raulrodriguezmesia-blip/mnemosyne)

> **Layer 3 of 5** in [Governance for Agentic Systems](https://github.com/raulrodriguezmesia-blip/raulrodriguezmesia-blip#governance-for-agentic-systems)  
> *Decision → Action → **Memory** → Constitution → Evaluation*

---

## 🎯 The Problem

AI agents increasingly share memory through platforms like **Meko**. But shared memory has a critical flaw: **any agent can write anything, and every other agent trusts it**. A single hallucinated or poisoned memory propagates across the entire agent society — with **no audit trail**, **no consensus**, **no evidence**.

This is **memory poisoning at scale**: one bad write → corrupted collective intelligence.

---

## ⚡ The Solution

**Mnemosyne is a governance layer** that sits between agents and shared memory stores (Meko, etc.). Every proposed memory write passes through a **Memory Constitution** — a multi-agent council that:

1. **Validates** — schema, source, confidence, contradictions
2. **Votes** — quorum-based consensus among council agents
3. **Records evidence** — immutable audit trail with cryptographic provenance
4. **Persists** — only validated, consensus-approved memories enter shared truth

> **Core Principle:** No memory becomes shared truth without multi-agent consensus and verifiable evidence.

---

## 🏗️ Architecture

```mermaid
flowchart LR
    subgraph Agents["🤖 Agent Society"]
        A1[Agent A]
        A2[Agent B]
        A3[Agent C]
    end

    subgraph Governance["🧩 Memory Governance (Mnemosyne)"]
        MC[Memory Constitution<br/>Multi-Agent Council]
        EL[Evidence Ledger<br/>Immutable + Provenance]
        MS[Memory Store<br/>Meko / SQLite / Postgres]
    end

    Agents -->|Propose Memory| MC
    MC -->|Validate + Vote| EL
    EL -->|Consensus Approved| MS
    MS -.->|Query| Agents

    classDef agent fill:#5f4a1e,stroke:#f59e0b,stroke-width:2px,color:#fff
    classDef gov fill:#1e3a5f,stroke:#3b82f6,stroke-width:2px,color:#fff
    classDef store fill:#1e5f3a,stroke:#22c55e,stroke-width:2px,color:#fff
    class A1,A2,A3 agent
    class MC,EL gov
    class MS store
```

---

## 🔄 How It Works

| Stage | Description | Governance Mechanism |
|-------|-------------|---------------------|
| **1. Propose** | Agent submits memory fact (subject, predicate, value, confidence, source) | Schema validation |
| **2. Validate** | Council agents check contradictions, duplicates, source credibility | Multi-agent review |
| **3. Vote** | Quorum-based consensus (configurable threshold) | Weighted or majority vote |
| **4. Evidence** | Every decision recorded with agent IDs, rationale, timestamps | Immutable ledger |
| **5. Persist** | Only consensus-approved memories enter shared store | Governed write |

---

## 🏛️ Memory Constitution

Rules defined in YAML, versionable, enforceable:

```yaml
# constitution/memory_charter.yaml
rules:
  - id: SCHEMA_VALID
    require: [subject, predicate, value, confidence, source]
  - id: CONFIDENCE_THRESHOLD
    min: 0.8
  - id: NO_CONTRADICTION
    check: existing_memory
  - id: SOURCE_REQUIRED
    min_sources: 1
```

---

## 📊 Current Status

| Component | Status |
|-----------|--------|
| Memory Constitution Engine | ✅ Implemented |
| Multi-Agent Council (simulated) | ✅ Implemented |
| Evidence Ledger (SQLite) | ✅ Implemented |
| Meko Integration | 🟡 In development |
| CLI: `propose`, `validate`, `consensus`, `verify` | 🟡 Partial |
| Tests | 🟡 In progress |
| Target: ContextCon 2027 submission | 🎯 Jan 17, 2027 |

---

## 🚀 Quick Start

```bash
# Clone
git clone https://github.com/raulrodriguezmesia-blip/mnemosyne.git
cd mnemosyne

# Install (Python 3.10+)
pip install -e .

# Run demo (simulated council)
python -m mnemosyne demo

# Propose a memory
python -m mnemosyne propose \
  --subject "api_endpoint" \
  --predicate "returns" \
  --value "user_profile" \
  --confidence 0.95 \
  --source "agent:memory_validator"

# Verify evidence ledger
python -m mnemosyne verify
```

---

## 📚 Documentation

- [Architecture](docs/ARCHITECTURE.md) — System design
- [Constitution](constitution/memory_charter.yaml) — Governance rules
- [Evidence Ledger](docs/EVIDENCE_LEDGER.md) — Schema and queries
- [Meko Integration](docs/MEKO_INTEGRATION.md) — In progress

---

## 🏷️ Governance Stack Position

[![Memory Governance](https://img.shields.io/badge/Layer-Memory_Governance-f59e0b?style=for-the-badge)](https://github.com/raulrodriguezmesia-blip/mnemosyne)
[![Mnemosyne](https://img.shields.io/badge/Project-Mnemosyne-5f4a1e?style=for-the-badge)](https://github.com/raulrodriguezmesia-blip/mnemosyne)

> **Layer 3 of 5** in [Governance for Agentic Systems](https://github.com/raulrodriguezmesia-blip/raulrodriguezmesia-blip#governance-for-agentic-systems)  
> *Decision → Action → **Memory** → Constitution → Evaluation*

---

## 📄 License

MIT License — see [LICENSE](LICENSE).

---

## 📌 Status

**In active development** — Target: ContextCon 2027 submission (Jan 17, 2027).  
Core governance engine implemented. Meko integration and CLI completion in progress.