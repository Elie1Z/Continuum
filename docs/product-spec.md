# Continuum: Product Specification
**Google Cloud All Things Agentic Hackathon 2026 — Taskmaster Track**

---

## 1. Executive Summary & Core Thesis

Most contemporary AI assistants follow an ephemeral, reactive paradigm:
$$\text{Prompt} \longrightarrow \text{Reason} \longrightarrow \text{Act} \longrightarrow \text{Respond} \longrightarrow \text{Terminate}$$

When the interaction terminates, the assistant loses responsibility. It does not track whether downstream consequences develop, whether external parties shift schedules, or whether the user's ultimate desired state is actually maintained over time.

**Continuum** introduces **Continuous State Reconciliation** for human intentions:
$$\text{Observe} \longrightarrow \text{Update State} \longrightarrow \text{Detect Drift} \longrightarrow \text{Reconcile} \longrightarrow \text{Check Authority} \longrightarrow \text{Act} \longrightarrow \text{Verify} \longrightarrow \text{Persist}$$

A task disappears once executed. An **intention persists**, and Continuum remains responsible across multiple external events until reality is reconciled with the user's desired state.

---

## 2. Core Principles & Philosophy

### 2.1 The LLM is NOT the Source of Truth
- **Probabilistic Reasoning vs. Deterministic Guarantees:** LLMs excel at semantic parsing, unstructured text extraction, and drafting contextual communications. They must never be the authority on mathematical interval overlap, invariant satisfaction, or execution permissions.
- **Strict Role Separation:**
  - **Gemini (Google ADK):** Translates messy, unstructured external signals (emails, notifications) into validated, strongly-typed semantic facts.
  - **Deterministic Software:** Enforces requirements, evaluates calendar conflict math, checks authority policies, manages state transitions, executes idempotent actions, and independently verifies external state.

### 2.2 Confidence Never Equals Authority
An AI model reporting $99.9\%$ confidence that an appointment was rescheduled still has **zero authority** to alter protected commitments or send external communications without explicit policy clearance. Autonomy is governed strictly by a deterministic **Policy Guard**.

### 2.3 Closed-Loop Action Verification
An action is not complete when an API returns HTTP `200 OK`. It is complete only when Continuum performs a separate read-back query to verify that the observed external reality matches the target state.

---

## 3. What Continuum Is and Is NOT

| Continuum Is | Continuum Is NOT |
| :--- | :--- |
| **A continuous intention reconciliation engine** | A conversational chatbot or prompt wrapper |
| **A persistent multi-turn commitment guardian** | A one-off task manager or to-do list app |
| **A deterministic authority & verification guard** | A Zapier/IFTTT brittle rule-trigger clone |
| **A state machine tracking real-world drift** | An email inbox triage assistant |

---

## 4. The Intention & Requirement Model

### 4.1 Concepts
1. **Intention:** A persistent human goal or commitment (e.g., *"Attend Annual Cardiology Exam with Dr. Smith"*).
2. **Requirements:** Rules and constraints bound to the intention:
   - *Travel Buffers:* e.g., $30\text{ minutes}$ required before and after.
   - *Protected Commitments:* Zero overlap permitted with high-priority or multi-attendee events (e.g., *Series A Investor Pitch*).
3. **Current Reality vs. Desired State:**
   - *Current Reality:* The actual state dictated by external systems (e.g., Clinic moved appointment to 15:30).
   - *Desired State:* Attend the appointment without violating protected commitments.
4. **Reconciliation Status:**
   - `RECONCILED`: Reality satisfies the intention and all requirements.
   - `PENDING_RECONCILIATION`: Reality has drifted and created an unresolved conflict. Next action (e.g., request reschedule) has been taken, and the system is actively tracking the intention until resolved.
   - `RESOLVED`: A subsequent external event aligns reality with the desired state.

### 4.2 Lifecycle State Machine

```mermaid
stateDiagram-v2
    [*] --> Reconciled: Intention Registered (State A)
    
    Reconciled --> ChangeDetected: External Event Received
    ChangeDetected --> EvaluateRequirements: Gemini Extracts Fact & State Updated
    
    EvaluateRequirements --> Reconciled: Invariants Met (No Conflict)
    EvaluateRequirements --> PolicyCheck: Invariant Violated / Buffer Shift
    
    PolicyCheck --> AutonomousRepair: Solo/Buffer Only (Autonomous Allowed)
    PolicyCheck --> ApprovalRequired: Protected Conflict / Email Needed
    
    AutonomousRepair --> ReadBackVerify: Update Calendar
    ReadBackVerify --> Reconciled: Verified (State B)
    
    ApprovalRequired --> PendingReconciliation: User Approves Action (e.g., Email Sent)
    PendingReconciliation --> ChangeDetected: Subsequent External Event Received
    ChangeDetected --> EvaluateRequirements: Check New State
    EvaluateRequirements --> ReadBackVerify: Conflict Eliminated
    ReadBackVerify --> Resolved: Verified (State C -> Resolved)
```

---

## 5. Authority & Policy Framework

Every detected change triggers a deterministic policy evaluation. Actions fall into two clear categories:

```
+-----------------------------------------------------------------------------------------+
|                                    AUTHORITY TIERS                                      |
+------------------------------------+----------------------------------------------------+
| Tier 1: Autonomous Action Allowed  | Permitted ONLY if:                                 |
|                                    | 1. Action affects solo flexible focus blocks.      |
|                                    | 2. Re-establishes travel/prep buffers.            |
|                                    | 3. Target slot has zero protected conflicts.       |
+------------------------------------+----------------------------------------------------+
| Tier 2: Approval Required (HITL)   | Mandatory User Clearance IF:                       |
|                                    | 1. Multi-attendee / protected commitment impacted. |
|                                    | 2. External email or communication is drafted.     |
|                                    | 3. Schedule conflict cannot be solved cleanly.     |
+------------------------------------+----------------------------------------------------+
```

---

## 6. Functional Requirements

### 6.1 Ingress & Signal Observation
- Ingest real-world events from **Gmail** (via Pub/Sub webhook or polling simulator).
- Ingest current state from **Google Calendar API**.
- Provide a deterministic **Event Simulator** at the exact same ingress boundary to reliably replay webhook events during testing, grading, and live demo.

### 6.2 Semantic Fact Extraction (Gemini 3.5 via Google ADK)
- Extract structured, strongly-typed `EventFact` instances:
  - `event_type`: `RESCHEDULE_CONFIRMED | CANCELLATION | INQUIRY`
  - `entity_references`: Provider names, dates, times.
  - `is_definitive`: Boolean.
  - `extracted_start_time` / `extracted_end_time` (ISO 8601).
- Fail-safe schema validation via Pydantic v2.

### 6.3 Deterministic Invariant & Conflict Engine
- Match extracted facts to stored active intentions using entity identifiers.
- Preserve the external reality truth on the calendar representation.
- Compute interval math to detect buffer violations and collisions with protected commitments.
- Output a deterministic `ReconciliationPlan`.

### 6.4 Deterministic Execution & Read-Back Verification
- Execute calendar mutations using Google Calendar API.
- Execute Read-Back: Query Google Calendar for target event ID and assert that observed state matches expected reconciled state.
- If verified $\rightarrow$ Update status and write audit trail.

### 6.5 Real-Time Audit Trail
- Maintain an append-only JSON audit ledger in Firestore recording:
  1. Triggering event details.
  2. Extracted structured fact.
  3. Policy decision and rationale.
  4. Action performed.
  5. Read-back verification result.
  6. Timestamp and final intention status.

---

## 7. Safety Guards & Non-Functional Requirements

1. **Idempotency:** Every external event is hashed (`hash(source_id, timestamp, payload)`). Duplicate events within 24 hours are discarded.
2. **Cascade & Loop Suppression:** Mutations originating from Continuum include tracking metadata (`continuum_managed: true`). Incoming events matching Continuum-originated mutations are ignored.
3. **Graceful Escalation:** If Gemini cannot parse an email or returns low confidence, the intention transitions to `Approval Required` without corrupting state.
4. **Latency:** End-to-end reconciliation cycle $\le 3.5\text{ seconds}$.
