# Continuum: The Killer Demo Scenario
**Google Cloud All Things Agentic Hackathon 2026 — Taskmaster Track**

---

## 1. Core Thesis & Demo Objective

**The Central Message:**
> *"A normal assistant handles separate tasks or emails in isolation. Continuum maintains a persistent intention over time and stays responsible for it across multiple external changes until reality is reconciled with the user's desired state."*

**Target Duration:** 2 minutes 45 seconds  
**Key Capabilities Proven:**
1. **Autonomous Self-Healing:** Safe, non-disruptive drift is repaired without prompting the user.
2. **Deterministic Safety Guard:** Confidence never equals authority; real conflicts cannot be wished away, and actions requiring permission are strictly escalated.
3. **Persistent Multi-Turn Intention:** A single intention stays alive across multiple external events until full resolution is achieved.
4. **Closed-Loop Verification:** Deterministic read-back checks on external state before marking anything resolved.

---

## 2. The Three States of Continuum

The demonstration explicitly guides judges through three core system states:

```
+-----------------------------------------------------------------------------------------+
|                                    THE THREE STATES                                     |
+------------------------------------+----------------------------------------------------+
| State A: Reconciled                | Current reality satisfies the user's intention     |
|                                    | and all requirements.                              |
+------------------------------------+----------------------------------------------------+
| State B: Drift Detected &          | A safe external change occurs; Continuum fixes     |
|          Autonomously Repaired     | downstream state without bothering the user.       |
+------------------------------------+----------------------------------------------------+
| State C: Drift Detected &          | A consequential conflict occurs. External reality  |
|          Reconciliation Pending    | is updated, but desired state is violated.         |
|                                    | Continuum requests approval, takes permitted       |
|                                    | action, and stays active until a later event       |
|                                    | finally brings the intention to RESOLVED.          |
+------------------------------------+----------------------------------------------------+
```

---

## 3. Setup & Baseline Environment

### 3.1 Persona & Active Intention
- **User:** Alex (Startup Founder)
- **Persistent Intention:** *"Attend Annual Cardiology Exam with Dr. Smith"*
- **Defined Requirements:**
  1. Travel Buffer: $30\text{ minutes}$ required before and after exam.
  2. Protected Commitment: Zero overlap with **Series A Investor Pitch** (16:00 - 17:00).
- **Communication & Authority Policy:**
  - *Autonomous Action Allowed:* Shift flexible solo focus blocks and travel buffers.
  - *Approval Required:* Send external emails or modify multi-attendee meetings.

### 3.2 Initial Google Calendar State (State A — Reconciled)
- `12:00 - 13:30`: Solo Focus Work (Flexible)
- `13:30 - 14:00`: [Continuum Buffer] Travel to Clinic
- `14:00 - 15:00`: **Cardiology Exam with Dr. Smith (Intention Target)**
- `15:00 - 15:30`: [Continuum Buffer] Travel from Clinic
- `16:00 - 17:00`: **Series A Investor Pitch (Protected Commitment — 4 External Attendees)**
- **System Status:** `Reconciled` (All requirements satisfied).

---

## 4. Step-by-Step Demo Flow

```mermaid
sequenceDiagram
    autonumber
    actor Clinic as Clinic Reception (Gmail)
    participant Ingress as Ingress Boundary (Gmail / Simulator)
    participant Extractor as Semantic Extractor (Gemini 3.5 ADK)
    participant Engine as Invariant & Reconciliation Engine
    participant Policy as Policy Guard (Deterministic)
    participant GCal as Google Calendar API
    actor Alex as User (Alex)

    %% ACT 1: SAFE AUTONOMOUS REPAIR
    Note over Engine: STATE A: Reconciled (Dr. Smith @ 14:00)
    Clinic->>Ingress: Event 1: "Dr. Smith moved your appointment to 13:00 today"
    Ingress->>Extractor: Raw payload
    Extractor-->>Engine: Structured Fact: { start: 13:00, end: 14:00, is_definitive: true }
    Engine->>Policy: Requirement check: Buffers move to 12:30-13:00 & 14:00-14:30
    Note over Policy: Policy Check: Solo blocks only -> Autonomous Action Allowed
    Engine->>GCal: Patch appointment to 13:00, adjust travel buffers
    GCal-->>Engine: 200 OK
    Engine->>GCal: Read-back verify actual calendar state
    Note over Engine: STATE B: Drift Autonomously Repaired -> Reconciled

    %% ACT 2: CONFLICT & PENDING RECONCILIATION
    Clinic->>Ingress: Event 2: "Emergency surgery. Dr. Smith moved appointment to 15:30 today"
    Ingress->>Extractor: Raw payload
    Extractor-->>Engine: Structured Fact: { start: 15:30, end: 16:30 }
    Note over Engine: Update External Reality: Appointment is now 15:30-16:30
    Engine->>Policy: Invariant check: Exam + buffer (15:30-17:00) collides with 16:00 Investor Pitch!
    Note over Policy: Policy Check: Multi-attendee conflict + external email -> Approval Required
    Engine->>Alex: Present Conflict Diff & Draft Reschedule Email
    Alex->>Engine: One-click "Approve & Send Reschedule Email"
    Engine->>Clinic: Send email via Gmail API: "Conflict at 16:00. Please reschedule to tomorrow morning."
    Note over Engine: STATE C: Reconciliation Pending (Awaiting Clinic Response)

    %% ACT 3: CLOSED-LOOP RESOLUTION
    Clinic->>Ingress: Event 3: "Confirmed. Your appointment is moved to tomorrow at 09:00 AM"
    Ingress->>Extractor: Raw payload
    Extractor-->>Engine: Structured Fact: { start: Tomorrow 09:00, end: Tomorrow 10:00 }
    Note over Engine: Matched to SAME Intention in Reconciliation Pending
    Engine->>Policy: Requirement check: Tomorrow morning is clear. No conflicts.
    Note over Policy: Policy Check: Safe slot -> Autonomous Action Allowed
    Engine->>GCal: Patch Google Calendar to Tomorrow 09:00 + set buffers
    Engine->>GCal: Read-back verify calendar state
    Note over Engine: STATE RESOLVED: Persistent Intention Reconciled!
```

---

## 5. Detailed Act Breakdown

### Act 1: State A — The Reconciled Baseline (0:00 - 0:30)
- **Visual:** Dashboard displayed side-by-side with real Google Calendar.
- **Presenter:** *"Alex has one critical intention today: attend his cardiology exam with Dr. Smith, while protecting his 16:00 Series A Investor Pitch and maintaining travel buffers."*
- **Dashboard State:**
  - Intention: `Attend Cardiology Exam with Dr. Smith`
  - Current Reality: `Today 14:00 - 15:00`
  - Status: `Reconciled`

---

### Act 2: State B — Drift Detected and Autonomously Repaired (0:30 - 1:15)
- **External Trigger (Event 1):** Automated notification from clinic arrives in Gmail:
  > *"Notice: Dr. Smith's schedule opened up early today. Your Cardiology Exam has been moved from 14:00 to 13:00."*
- **Continuum Execution (Zero Prompts from Alex):**
  1. **Ingress:** Event received at the standard ingestion boundary.
  2. **Semantic Extraction:** Gemini 3.5 extracts structured fact (`start: 13:00`, `end: 14:00`, `is_definitive: true`).
  3. **Requirement Check:** Engine calculates new travel buffer windows (`12:30 - 13:00` and `14:00 - 14:30`).
  4. **Policy Check:** The shift only affects flexible solo focus time. **Autonomous Action Allowed**.
  5. **Action & Verification:** Calendar actuator moves the event and travel blocks to 13:00, then performs an independent read-back query to Google Calendar to verify the new state.
- **Dashboard State:** Flashes `Change Detected` $\to$ `Repaired Autonomously` $\to$ `Reconciled`.
- **Presenter Takeaway:** *"Alex didn't have to notice an email, copy-paste into a chatbot, or manually adjust his schedule. The invariant was self-healing because it was within his approved autonomous policy."*

---

### Act 3: State C — Drift Detected, Policy Guard Halted, Reconciliation Pending (1:15 - 2:05)
- **External Trigger (Event 2):** Urgent email from clinic arrives:
  > *"Urgent Notice: An emergency surgery arose. Dr. Smith must reschedule your exam to 15:30 - 16:30 today."*
- **Continuum Execution:**
  1. **Acknowledge Reality:** The real external appointment is now at `15:30 - 16:30`. Continuum records this truth.
  2. **Requirement Evaluation:** Exam ($15:30 - 16:30$) plus return travel ($16:30 - 17:00$) directly collides with the $16:00 - 17:00$ **Series A Investor Pitch**.
  3. **Deterministic Policy Guard:**
     - Moving the investor pitch is forbidden (multi-attendee).
     - Deleting the appointment does not solve the real-world need.
     - Sending an email to the clinic requires explicit approval.
     - **Confidence $\neq$ Authority:** Continuum halts autonomous execution.
  4. **State Transition:** Status transitions to **`Reconciliation Pending (Conflict Detected)`**.
  5. **User Action:** Dashboard presents a clean decision card:
     - **Conflict:** Overlap with Protected Series A Investor Pitch ($16:00 - 17:00$).
     - **Proposed Next Action:** Send email to clinic:
       > *"Dr. Smith's office: I have an immovable commitment at 16:00 today. Could we reschedule this exam to tomorrow morning?"*
  6. **Alex Action:** Alex clicks **"Approve & Send Email"**.
  7. **Execution:** Continuum sends the email via Gmail API and sets intention state to **`Reconciliation Pending (Awaiting Clinic Response)`**.
- **Presenter Takeaway:** *"Notice what Continuum did NOT do. It did not hallucinate open slots it doesn't know about. It did not silently cancel an important meeting. And it did not mark the task 'done' just because an email was sent. The intention remains active and pending."*

---

### Act 4: Completing the Loop — Reconciliation Resolved (2:05 - 2:45)
- **External Trigger (Event 3):** Clinic replies via Gmail:
  > *"Confirmed. We have rescheduled Dr. Smith's exam to tomorrow at 09:00 AM."*
- **Continuum Execution:**
  1. **Persistent Intention Match:** Ingress receives the reply and Gemini links it to the **SAME ongoing intention** currently in `Reconciliation Pending`.
  2. **Requirement Evaluation:** Exam tomorrow at 09:00–10:00 + travel buffers (`08:30 - 09:00` and `10:00 - 10:30`). Tomorrow morning is completely open. Conflict is eliminated.
  3. **Policy Check:** Moving to a verified open slot without conflicts is **Autonomous Action Allowed**.
  4. **Action & Verification:** Updates Google Calendar for tomorrow at 09:00, sets buffers, and executes read-back verification.
  5. **Final Status:** **`Reconciled & Resolved`**.
- **Audit Ledger:** Displays the complete chronological trail:
  $$\text{Event 1 (Auto-repaired)} \longrightarrow \text{Event 2 (Conflict \& Email Sent)} \longrightarrow \text{Event 3 (Resolved)}$$
- **Presenter Closing:** *"This is the essence of Continuum. One persistent human commitment. Three external events over time. Zero dropped context. Deterministic safety at every step."*

---

## 6. Audit Trail Schema (No Fluff / No "Proof Hashes")

The audit trail is a clean, structured JSON ledger stored in Firestore:

```json
{
  "ledger_id": "ledg_90214a",
  "intention_id": "intent_cardiology_dr_smith",
  "timestamp": "2026-08-25T14:32:00Z",
  "triggering_event": {
    "source": "gmail",
    "message_id": "msg_clinic_reply_03",
    "snippet": "Confirmed. We have rescheduled Dr. Smith's exam to tomorrow at 09:00 AM."
  },
  "extracted_fact": {
    "event_type": "RESCHEDULE_CONFIRMED",
    "entity": "Dr. Smith",
    "new_start_time": "2026-08-26T09:00:00",
    "new_end_time": "2026-08-26T10:00:00"
  },
  "policy_decision": {
    "tier": "AUTONOMOUS_ALLOWED",
    "reason": "Target time slot has zero conflicts with protected commitments"
  },
  "action_performed": {
    "type": "CALENDAR_UPDATE",
    "target_event_id": "gcal_dr_smith_exam",
    "new_start": "2026-08-26T09:00:00",
    "buffers_created": ["2026-08-26T08:30:00", "2026-08-26T10:00:00"]
  },
  "verification_result": {
    "verified": true,
    "observed_start": "2026-08-26T09:00:00",
    "observed_end": "2026-08-26T10:00:00"
  },
  "final_intention_status": "RESOLVED"
}
```

---

## 7. Deterministic Event Simulator Design

The simulator does **not** bypass business logic or use a fake demo branch:
- It pushes synthetic email payloads directly to the **identical FastAPI ingress endpoint** (`/api/v1/ingress/event`) used by the real Gmail Pub/Sub webhook.
- Everything downstream (Gemini extraction, invariant calculation, policy evaluation, calendar mutation, read-back verification, and Firestore ledger persistence) runs through the **exact same production code paths**.
- Provides instant 1-click execution on the demo dashboard:
  - Button 1: *"Inject Event 1: Clinic Moves to 13:00"*
  - Button 2: *"Inject Event 2: Clinic Moves to 15:30 (Conflict)"*
  - Button 3: *"Inject Event 3: Clinic Confirms Tomorrow 09:00 (Resolution)"*
