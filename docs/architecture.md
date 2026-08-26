# Continuum: System Architecture & Technical Design
**Google Cloud All Things Agentic Hackathon 2026 — Taskmaster Track**

---

## 1. System Topology & Architecture Overview

```mermaid
graph TD
    subgraph Ingress Layer
        GMAIL[Gmail Webhook / Pub/Sub]
        SIM[Deterministic Event Simulator]
        INGRESS_API["/api/v1/ingress/event (Unified Boundary)"]
    end

    subgraph Semantic Layer (Probabilistic)
        ADK[Google ADK / Gemini 3.5]
        SCHEMA[Pydantic Schema Validator]
    end

    subgraph Core Engine (Deterministic)
        STORE[(Firestore State Store)]
        INV_ENG[Requirement & Conflict Engine]
        POL_GUARD[Authority & Policy Guard]
        PLANNER[Reconciliation Planner]
    end

    subgraph Actuator & Verification Layer
        CAL_ACT[Google Calendar Actuator]
        MAIL_ACT[Gmail API Actuator]
        READ_VER[Closed-Loop Read-Back Verifier]
    end

    subgraph Observability
        LEDGER[(Firestore Audit Ledger)]
        DASH[State Diff Dashboard / SSE]
    end

    GMAIL --> INGRESS_API
    SIM --> INGRESS_API
    INGRESS_API --> ADK
    ADK -->|JSON Output| SCHEMA
    SCHEMA -->|Validated EventFact| INV_ENG

    STORE <-->|Fetch Intentions, Requirements & Calendar State| INV_ENG
    INV_ENG -->|Detected Conflict / Drift| POL_GUARD
    POL_GUARD -->|Autonomous Allowed: Action Plan| CAL_ACT
    POL_GUARD -->|Approval Required: Decision Card| DASH

    DASH -->|User Approves Email Action| MAIL_ACT
    MAIL_ACT -->|Send Reschedule Request| GMAIL
    CAL_ACT -->|API Mutation| GCAL[(Google Calendar API)]
    GCAL -.->|Read Actual State| READ_VER
    READ_VER -->|Verify Actual == Target| STORE
    READ_VER -->|Log Mutation Trail| LEDGER
    LEDGER --> DASH
```

---

## 2. Core Subsystems

### 2.1 Ingress Layer (Unified Boundary)
- **Single Ingress Contract:** All external signals (live Gmail Pub/Sub webhook pushes and synthetic demo simulator payloads) enter the engine through the **exact same endpoint**: `/api/v1/ingress/event`.
- **Deduplication:** Hash of `(source_id, timestamp, payload_hash)` with 24-hour TTL prevents re-processing duplicate webhooks.

### 2.2 Semantic Extraction Layer (Probabilistic)
- **Model:** Gemini 3.5 via Google ADK (`google-adk` / `google-genai`).
- **Contract:** Translates unstructured email bodies into strongly-typed `ExtractedEventFact` models.
- **Fail-Safe:** If Pydantic validation fails or confidence is $<0.85$, the event transitions to `APPROVAL_REQUIRED` for human review without mutating state.

```python
class ExtractedEventFact(BaseModel):
    source_message_id: str
    event_type: Literal["RESCHEDULE_CONFIRMED", "RESCHEDULE_PROPOSED", "CANCELLED", "INFO_UPDATE"]
    sender: str
    anchor_reference: str  # e.g., "Dr. Smith"
    new_start_time: datetime
    new_end_time: datetime
    confidence_score: float
    is_definitive: bool
    summary_rationale: str
```

### 2.3 Intention & State Store (Firestore)
Continuum persists state across four Firestore collections:

1. **`intentions`**: Stores active human intentions, current external reality, desired state, and status (`RECONCILED`, `PENDING_RECONCILIATION`, `RESOLVED`).
2. **`requirements`**: Travel buffers ($30\text{m}$) and links to protected commitments.
3. **`entity_mappings`**: Bidirectional lookups mapping senders (`clinic@domain.com`, `Dr. Smith`) to `intention_id`.
4. **`audit_ledger`**: Append-only log of triggering events, extracted facts, policy decisions, actions, and verification results.

### 2.4 Deterministic Requirement & Conflict Engine
The mathematical core of Continuum. It does **not** use an LLM.

- **Preserve Truth First:** When an external confirmation arrives (e.g. appointment at 15:30), the external state is recorded at 15:30.
- **Interval Arithmetic:** Computes required travel buffers (`15:00 - 15:30` and `16:30 - 17:00`) and evaluates overlap against the protected commitment timeline (`16:00 - 17:00 Series A Pitch`).
- **Output:** `ConflictReport(has_conflict=True, conflicting_events=[...], required_action="REQUEST_RESCHEDULE")`.

### 2.5 Authority & Policy Guard
Enforces strict boundaries:

```python
class PolicyGuard:
    def evaluate(self, plan: ActionPlan, intention: IntentionDocument) -> PolicyDecision:
        if plan.requires_external_email:
            return PolicyDecision(
                tier=AuthorityTier.APPROVAL_REQUIRED,
                reason="Sending external emails to clinic requires user approval"
            )
        if plan.affects_protected_commitment:
            return PolicyDecision(
                tier=AuthorityTier.APPROVAL_REQUIRED,
                reason="Conflict with protected multi-attendee commitment cannot be moved autonomously"
            )
        return PolicyDecision(
            tier=AuthorityTier.AUTONOMOUS_ALLOWED,
            reason="Action only shifts flexible solo buffers and clear target slot"
        )
```

### 2.6 Actuator & Closed-Loop Verifier
- **Calendar Actuator:** Updates Google Calendar events and buffer blocks.
- **Email Actuator:** Sends user-approved reschedule requests via Gmail API.
- **Read-Back Verifier:** Queries Google Calendar directly after mutation to assert that `observed.start == target.start` and `observed.end == target.end`.

---

## 3. Data Flow & The 3-State Lifecycle

```
[Event 1: Move to 13:00]
       │
       ▼
   Gemini Extractor ──► Engine: Solo Buffer Shift ──► Policy: Autonomous Allowed
                                                                 │
                                                                 ▼
                                                        GCal Patch & Verify
                                                                 │
                                                                 ▼
                                                       [State A/B: RECONCILED]

[Event 2: Move to 15:30]
       │
       ▼
   Gemini Extractor ──► Engine: Conflict w/ 16:00 Pitch ──► Policy: Approval Required
                                                                 │
                                                                 ▼
                                                        User Approves Email
                                                                 │
                                                                 ▼
                                                       Gmail Send Reschedule
                                                                 │
                                                                 ▼
                                                  [State C: PENDING_RECONCILIATION]

[Event 3: Confirmed Tomorrow 09:00]
       │
       ▼
   Gemini Extractor ──► Match Persistent Intention ──► Engine: 09:00 Clear ──► Policy: Autonomous
                                                                                   │
                                                                                   ▼
                                                                          GCal Patch & Verify
                                                                                   │
                                                                                   ▼
                                                                          [State: RESOLVED]
```

---

## 4. Anti-Loop & Cascade Prevention

1. **Origin Stamp:** Every calendar mutation embeds `extendedProperties.private.continuum_managed = "true"`.
2. **Correlation Matching:** Incoming calendar webhooks carrying Continuum's `reconciliation_id` are recognized as echo confirmations, not new external triggers.
3. **Max Turn Rate:** Intentions cannot trigger more than 3 autonomous updates in a 10-minute window before locking to `APPROVAL_REQUIRED`.

---

## 5. Technology Stack

- **Backend:** Python 3.12 + FastAPI + Pydantic v2.
- **AI / Semantic Layer:** Gemini 3.5 via Google ADK (`google-adk` / `google-genai`).
- **Cloud Infrastructure:** Google Cloud Run + Google Cloud Firestore + Google Cloud Pub/Sub.
- **Integrations:** Google Calendar REST API v3, Gmail REST API v1.
- **Testing:** `pytest` unit test suite for state machines, interval math, and the 3-event sequence.
