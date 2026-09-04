# Continuum — AI Agent Architecture & Technical Handover Document

> **Document Version:** 1.0.0 (Submission-Frozen Core)  
> **Target Audience:** Incoming AI Assistants / Autonomous Engineers continuing development on Continuum.  
> **Repository:** `https://github.com/Elie1Z/Continuum`  
> **Test Status:** 102/102 Hermetic Tests Passing (100% Success Rate)  
> **Category:** Taskmaster (Autonomous Systems & Continuous State Reconciliation)

---

## 1. Executive Summary & Paradigm Shift

Most AI agents built today are **disposable task-executors**:
$$\text{Prompt} \longrightarrow \text{Reason} \longrightarrow \text{Act} \longrightarrow \text{Respond (Agent Dies)}$$

**Continuum** is a **Personal State Runtime**. It changes the fundamental unit of autonomy from an ephemeral task to a **persistent human intention**:
$$\text{Observe} \longrightarrow \text{Update State} \longrightarrow \text{Detect Drift} \longrightarrow \text{Policy Check} \longrightarrow \text{Actuate} \longrightarrow \text{Closed-Loop Verify} \longrightarrow \text{Persist Lineage}$$

### Core Mental Model:
1. **The Core Motto:** `confidence != authority`. An LLM having 100% certainty about how to resolve a calendar conflict does **not** grant the runtime permission to mutate protected commitments.
2. **Persistent Desired State:** Continuum maintains long-running human commitments (e.g. *"Attend cardiology appointment with Dr. Smith without violating protected commitments"*).
3. **Multi-Event Lineage:** When multiple external events arrive across days or weeks (e.g. doctor moves to 13:00 $\to$ emergency move to 15:30 $\to$ user approves negotiation draft $\to$ clinic confirms tomorrow at 09:00), Continuum recognizes they belong to the **same persistent intention** rather than spawning disconnected tasks.
4. **Closed-Loop Verification:** Never trust the response code of a `PATCH` or `POST` request. Continuum always executes an independent read-back query (`GET`) against external APIs to confirm reality matches the desired outcome before declaring resolution.

---

## 2. Codebase Map & Directory Structure

```text
continuum/
├── src/continuum/
│   ├── actuators/
│   │   ├── auth.py              # Google OAuth2 credentials loader (local token.json & Secret Manager)
│   │   ├── calendar.py          # Google Calendar API adapter (idempotent mutations & buffer management)
│   │   └── verifier.py          # Closed-Loop Verifier (independent read-back GET verification)
│   ├── engine/
│   │   └── invariants.py        # Invariant & reconciliation engine (scoring, buffer math, conflict checks)
│   ├── ingress/
│   │   ├── gmail/
│   │   │   ├── client.py        # Live & Mock Gmail REST API v1 client (MIME decoding & history.list)
│   │   │   └── source.py        # GmailEventSource (Pub/Sub message handling, token-bucket leases)
│   │   ├── boundary.py          # Unified FastAPI Ingress router, Pub/Sub webhook & judge UI dashboard
│   │   └── events.py            # NormalizedEvent schema (SHA-256 deduplication hashing)
│   ├── models/
│   │   ├── schemas.py           # Core Pydantic schemas (Commitment, Requirement, EventFact, AuditLedger)
│   │   └── state.py             # Enums: IntentionStatus, DecisionStatus, AuthorityTier, Classification
│   ├── policy/
│   │   └── guard.py             # Deterministic Policy Guard (enforcing authority boundaries)
│   ├── semantic/
│   │   ├── extractor.py         # Gemini 3.5+ (gemini-2.5-flash) structured fact extraction
│   │   └── prompts.py           # Structured output system instructions for Gemini
│   ├── storage/
│   │   └── repository.py        # State Repositories: InMemory, DurableJson, and Firestore
│   ├── cli.py                   # Terminal CLI for live daemon & simulator modes
│   ├── config.py                # Environment configuration loader (ContinuumConfig)
│   ├── credentials.py           # Credential discovery & token redaction utilities
│   ├── daemon.py                # Autonomous background worker monitoring Gmail historyId
│   ├── demo.py                  # Pre-demo diagnostic health check & deterministic state reset CLI
│   ├── pipeline.py              # Central ReconciliationPipeline orchestrating the 7-step loop
│   ├── server.py                # FastAPI web server entrypoint
│   ├── telemetry.py             # Structured JSON telemetry logging with automatic secret redaction
│   └── temporal.py              # IANA timezone parser, wall-clock conversion, and contextual resolution
├── tests/                       # 102 automated unit & integration tests
│   ├── test_phase1_vertical_slice.py
│   ├── test_phase2_gmail_integration.py
│   ├── test_phase2_6_production_readiness.py
│   ├── test_phase3_concurrency.py
│   ├── test_phase3_daemon_and_health.py
│   ├── test_phase3_gemini_failures.py
│   ├── test_phase3_retries_and_deadletter.py
│   ├── test_phase3_temporal.py
│   ├── test_phase3_watch_lifecycle.py
│   ├── test_phase4_human_in_the_loop.py
│   └── test_phase5_persistent_intention.py
├── scripts/
│   ├── deploy_cloud_run.sh      # Cloud Run deployment script
│   ├── run_phase5_live_scenario.py # Live acceptance test runner
│   └── security_audit.py        # Automated secret & token scanner
└── docs/
    ├── architecture.md          # Full architectural specification
    ├── submission/              # Devpost copy, judging matrix, and video scripts
    └── AI_AGENT_HANDOVER.md     # This document
```

---

## 3. The 7-Step Reconciliation Pipeline

When an external event occurs, `ReconciliationPipeline.process_normalized_event` executes the following sequence:

```
[External Email / Webhook]
           │
           ▼
1. INGESTION & IDEMPOTENCY LEASE
   - Compute SHA-256 hash of (source_event_id + body).
   - Check if lease is active (prevents duplicate worker races).
           │
           ▼
2. GEMINI 3.5+ FACT EXTRACTION (`gemini-2.5-flash`)
   - Zero-shot JSON extraction: intention type (e.g. RESCHEDULE_CONFIRMED),
     new start/end wall-clock time, entity name, definitive flag.
   - Contextual timezone localization (user timezone vs explicit email timezone).
           │
           ▼
3. DETERMINISTIC INTENTION MATCHING (`InvariantEngine.match_commitment`)
   - Scores active/unresolved commitments by entity aliases and anchor IDs.
   - Prioritizes unresolved intentions over resolved ones.
   - FAILS CLOSED if multiple commitments match ambiguously.
           │
           ▼
4. CONSTRAINT & DRIFT EVALUATION
   - Calculates required travel buffers (e.g. 30 min before & 30 min after).
   - Queries Calendar for timeblock collisions.
   - Detects if new time overlaps protected external commitments (`PROTECTED_EXTERNAL`).
           │
           ▼
5. DETERMINISTIC POLICY GUARD (`PolicyGuard.evaluate`)
   - If solo/flexible block or Continuum travel buffer: `AUTONOMOUS_ACTION_ALLOWED`.
   - If protected multi-party meeting or external email draft: `APPROVAL_REQUIRED`.
           │
     ┌─────┴────────────────────────────────┐
     │                                      │
[AUTONOMOUS_ALLOWED]               [APPROVAL_REQUIRED]
     │                                      │
     ▼                                      ▼
6A. ACTUATE CALENDAR               6B. ESCALATE TO HUMAN
    - Patch anchor event time.         - Create `HumanDecision` card (NEEDS YOU).
    - Idempotently relocate buffers.   - Propose non-hallucinated reschedule draft.
    - Delete obsolete buffers.         - State -> `PENDING_RECONCILIATION`.
     │                                      │
     ▼                                      ▼
7A. CLOSED-LOOP VERIFICATION       7B. HUMAN APPROVAL
    - Direct independent GET query.    - User clicks `[Approve]`.
    - Compare observed vs target.      - Draft created in Gmail.
    - If match: `RESOLVED ✓`.          - State -> `PENDING_EXTERNAL_CONFIRMATION`.
```

---

## 4. Key Data Models & Lifecycle States

### 4.1 `Commitment` Lifecycle (`IntentionStatus`):
```text
ACTIVE / RECONCILED
        ↓ (External change arrives)
DRIFT_DETECTED
        ↓ (Protected conflict found)
PENDING_RECONCILIATION
        ↓ (User approves reschedule draft)
PENDING_EXTERNAL_CONFIRMATION
        ↓ (Clinic confirms new date & time)
AUTONOMOUS_ACTION_ALLOWED
        ↓ (Calendar patched & read-back verified)
RESOLVED ✓
```

### 4.2 Authority Tiers (`AuthorityTier`):
- `AUTONOMOUS_ALLOWED`: Action is strictly within solo/flexible buffers; runtime may modify calendar immediately.
- `APPROVAL_REQUIRED`: Action touches protected meetings or sends outbound communications; human decision card is created.
- `FORBIDDEN`: Action violates fundamental invariants; rejected outright.

### 4.3 Classification (`CommitmentClassification`):
- `PROTECTED_EXTERNAL`: Multi-party meetings, board meetings, investor pitches. Continuum can **never** reschedule autonomously.
- `FLEXIBLE_PERSONAL`: Solo focus time, gym blocks, commute windows. Continuum may move autonomously.

---

## 5. Proven Phase Milestones (Live Verified & Tested)

| Phase | Milestone Name | Live Verification & Test Proof |
| :--- | :--- | :--- |
| **Phase 1** | Vertical Slice & Invariant Engine | Deterministic buffer math, state models, closed-loop read-back verification. |
| **Phase 2** | Gmail Push Ingress & Webhooks | Real Google Cloud Pub/Sub push receiver, OAuth token loader, MIME parsing. |
| **Phase 3** | Unattended Daemon & Idempotency | Atomic distributed worker leases, exponential backoff, timezone edge cases. |
| **Phase 4** | Human-in-the-Loop & Refusal Model | Refusal of autonomous mutation on `Series A Investor Pitch`, scoped draft generation. |
| **Phase 5** | Multi-Event Intention Lineage | Same intention `intent_doctor_01` survives across 3 emails; buffer relocation; resolved verification. |
| **Phase 6** | Submission Lock & Polish | Clean security audit, judge dashboard, pre-demo diagnostic CLI, 102/102 tests. |

---

## 6. Critical Invariants for Future AI Assistants

When extending Continuum, you **MUST** uphold these non-negotiable rules:

1. **Never Bypass PolicyGuard:** Never allow Gemini or any LLM to execute tool calls directly against external APIs without passing through `PolicyGuard.evaluate()`.
2. **No Hallucinated Negotiation Slots:** When drafting negotiation emails for reschedule requests, never invent arbitrary alternative appointment slots unless explicitly confirmed by the user.
3. **No Mock Fallbacks in Live Mode:** If `CONTINUUM_MODE=live` and an API call (Gemini, Gmail, Calendar) fails, fail fast and report `PROCESSING_FAILED`. Do not silently fall back to mock extraction in production.
4. **Secret Redaction Invariant:** Never log raw OAuth tokens, refresh tokens, or API keys. Always route strings through `telemetry.redact_secret()`.
5. **Preserve Lineage:** When updating a `Commitment`, always call `commitment.record_transition(...)` so the complete multi-event history is preserved in state and audit trails.

---

## 7. Roadmap & Next-Level Expansion Ideas

Here are high-leverage areas for future development:

### 1. Multi-Participant & Family Calendar Coordination
- Extend `Requirement` to include dependencies on other people's commitments (e.g. *"Ensure spouse is free for childcare during the cardiology exam"*).
- Cross-calendar constraint evaluation.

### 2. Autonomous Two-Way Email Negotiation
- Allow the human to grant a **scoped negotiating mandate** (e.g. *"Negotiate any time tomorrow between 08:00 and 12:00 UTC without asking me again"*).
- Continuum handles multi-turn email replies with the clinic until finalized.

### 3. Multimodal & Multi-Channel Ingress
- Add WhatsApp Webhook, SMS (Twilio), and Google Voice voicemail transcript ingestion boundaries into `NormalizedEvent`.

### 4. Temporal Graph Optimizer
- Upgrade the linear conflict checker to a full constraint-satisfaction graph solver (e.g. finding the optimal rearrangement of 4 flexible focus blocks when a 2-hour appointment moves).

---

## 8. Developer Quickstart & Command Reference

### Run the Full Test Suite:
```powershell
$env:PYTHONPATH = "src"
python -m pytest tests/ -v
```

### Run Diagnostic Health Check:
```powershell
$env:PYTHONPATH = "src"
python -m continuum.demo health
```

### Deterministic Demo State Reset:
```powershell
$env:PYTHONPATH = "src"
python -m continuum.demo prepare
```

### Run Web Server & Dashboard:
```powershell
$env:PYTHONPATH = "src"
python -m uvicorn continuum.server:app --reload --port 8080
```

### Run Security Audit Scanner:
```powershell
python scripts/security_audit.py
```
