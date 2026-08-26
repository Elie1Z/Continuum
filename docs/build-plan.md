# Continuum: Phased Build Plan & Technical Roadmap
**Google Cloud All Things Agentic Hackathon 2026 — Taskmaster Track**

---

## 1. Build Philosophy: The Ugly Vertical Slice First

```
+-----------------------------------------------------------------------------------+
| PRIORITY #1: Headless End-to-End Invariant Engine (Zero UI, 100% Core Logic)      |
+-----------------------------------------------------------------------------------+
| Unified Ingress (/api/v1/ingress/event)                                           |
|   └──> Gemini Semantic Extraction (Google ADK)                                    |
|          └──> Requirement & Conflict Detection (Deterministic Math)               |
|                 └──> Policy Guard Clearance (Deterministic Authority)             |
|                        └──> Actuator Execution (Google Calendar / Gmail API)      |
|                               └──> Read-Back Verification (Closed Loop)           |
+-----------------------------------------------------------------------------------+
```

Frontend dashboards, Cloud Run deployments, and Pub/Sub webhooks are secondary wrappers. The core technical proof is the headless reconciliation loop running across the 3-event scenario.

---

## 2. Milestone Breakdown

### Phase 1: Headless Reconciliation Vertical Slice (Core Engine)
**Goal:** Run a single Python test suite that executes the complete 3-event scenario (`test_3_event_lifecycle.py`) synchronously.

- [ ] **M1.1: Core Data Models & Schemas (`src/continuum/models/`)**
  - Implement Pydantic v2 schemas: `Intention`, `Requirement`, `ExtractedEventFact`, `ConflictReport`, `ActionPlan`, `PolicyDecision`, `VerificationResult`, `AuditLedgerEntry`.
  - State enum: `RECONCILED`, `PENDING_RECONCILIATION`, `RESOLVED`.
- [ ] **M1.2: Deterministic Requirement & Interval Math Engine (`src/continuum/engine/`)**
  - Interval math for travel buffers, overlap calculations, and timeline conflict detection.
  - Unit tests verifying:
    - Normal state (no conflicts).
    - Shift to 13:00 (Solo buffer shift).
    - Shift to 15:30 (Collision with 16:00 protected pitch).
    - Shift to tomorrow 09:00 (Collision cleared).
- [ ] **M1.3: Authority & Policy Guard (`src/continuum/policy/`)**
  - Deterministic evaluation:
    - Tier 1: `AUTONOMOUS_ALLOWED` (Solo buffers, conflict-free slots).
    - Tier 2: `APPROVAL_REQUIRED` (Protected commitment collision, drafting external email).
- [ ] **M1.4: Semantic Extraction Layer (`src/continuum/semantic/`)**
  - Gemini 3.5 extractor with Google ADK / `google-genai`.
  - Zero-temperature JSON structured output with Pydantic validation.
- [ ] **M1.5: Actuators & Read-Back Verifier (`src/continuum/actuators/`)**
  - Google Calendar client (with Mock Adapter for test suite).
  - Gmail client (with Mock Adapter for test suite).
  - Closed-loop verifier asserting calendar start/end times match target state.
- [ ] **M1.6: End-to-End Test Suite (`tests/e2e/test_3_event_lifecycle.py`)**
  - Event 1: Move to 13:00 $\to$ Repaired autonomously $\to$ `RECONCILED`.
  - Event 2: Move to 15:30 $\to$ Conflict detected $\to$ Email approval requested $\to$ `PENDING_RECONCILIATION`.
  - Event 3: Move to tomorrow 09:00 $\to$ Matched to ongoing intention $\to$ Repaired $\to$ `RESOLVED`.

---

### Phase 2: State Persistence & Unified Ingress Pipeline
**Goal:** Connect the headless engine to Firestore and unified ingress API.

- [ ] **M2.1: Firestore State Repository (`src/continuum/storage/`)**
  - Implement Firestore adapter for `intentions`, `requirements`, `entity_mappings`, and `audit_ledger`.
  - In-memory / emulator fallback for fast local testing.
- [ ] **M2.2: Unified Ingress Service (`src/continuum/ingress/`)**
  - FastAPI `/api/v1/ingress/event` serving both Gmail Pub/Sub push webhooks and simulator test events.
  - 24-hour idempotency deduplication and cascade loop suppression.

---

### Phase 3: Observability Dashboard & HITL Interface
**Goal:** Visual evidence of continuous state tracking, live status changes, and one-click email approval.

- [ ] **M3.1: Server-Sent Events (SSE) Stream**
  - Real-time event stream broadcasting state machine transitions and audit ledger logs.
- [ ] **M3.2: Modern Lightweight Dashboard**
  - Intention Status Badge (`RECONCILED`, `PENDING_RECONCILIATION`, `RESOLVED`).
  - Interactive Conflict Card showing before/after diff and one-click "Approve & Send Email" button.
  - Event Simulator Bar with 3 instant demo trigger buttons:
    - Button 1: *"Inject Event 1: Clinic Moves to 13:00"*
    - Button 2: *"Inject Event 2: Clinic Moves to 15:30 (Conflict)"*
    - Button 3: *"Inject Event 3: Clinic Confirms Tomorrow 09:00 (Resolved)"*

---

### Phase 4: Cloud Deployment & Hackathon Submission Package
**Goal:** Deploy to Google Cloud Run and produce crisp demo assets.

- [ ] **M4.1: Cloud Run Deployment**
  - Dockerfile & Cloud Build configuration.
- [ ] **M4.2: Demo Automation & Video Asset**
  - 2m 30s walkthrough demonstrating the 3 states.

---

## 3. Definition of Done for Phase 1 Vertical Slice

The vertical slice is considered complete when the following command passes without errors:
```bash
pytest tests/e2e/test_3_event_lifecycle.py -v
```

Expected output:
1. **Event 1:** Parses email $\to$ Shifts buffer $\to$ Autonomous allowed $\to$ Updates calendar $\to$ Verifies $\to$ State is `RECONCILED`.
2. **Event 2:** Parses email $\to$ Records real 15:30 state $\to$ Detects conflict with 16:00 pitch $\to$ Flags approval required $\to$ Drafts reschedule email $\to$ Simulates user approval $\to$ Sends email $\to$ State is `PENDING_RECONCILIATION`.
3. **Event 3:** Parses reply $\to$ Matches same intention $\to$ Verifies 09:00 is conflict-free $\to$ Updates calendar $\to$ Verifies $\to$ State is `RESOLVED`.
