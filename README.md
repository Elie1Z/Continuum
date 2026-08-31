# Continuum

> **Continuum is a personal state runtime that continuously reconciles changing real-world commitments with the outcomes a user intends, within explicit authority boundaries.**

[![Tests](https://img.shields.io/badge/Tests-102%2F102%20Passing-brightgreen.svg)]()
[![Gemini](https://img.shields.io/badge/Gemini-3.5%2B%20(gemini--2.5--flash)-blue.svg)]()
[![Google Cloud](https://img.shields.io/badge/Google%20Cloud-Cloud%20Run%20%7C%20Pub%2FSub%20%7C%20Firestore-orange.svg)]()
[![Category](https://img.shields.io/badge/Hackathon-Taskmaster%20Track-purple.svg)]()

---

## The Problem
Today, humans serve as the manual synchronization layer across their digital lives. When a doctor moves an appointment by email, an airline delays a flight, or a client requests to meet earlier, the person must:
1. Notice the email.
2. Calculate the downstream impact on travel buffers, focus blocks, and existing meetings.
3. Manually edit Google Calendar.
4. Reach back out to negotiate if a hard conflict arises.

Existing AI assistants execute disposable, prompt-triggered **tasks** (*"Reschedule my 2 PM meeting"*). Once the prompt finishes, the agent dies. If the clinic later replies with a conflict or updates the time again, the agent is nowhere to be found.

---

## The Insight
Normal agents execute tasks. **Continuum maintains intentions.**

```text
Traditional Agent:
Prompt → Reason → Act → Respond (Dies)

Continuum (Personal State Runtime):
Observe
  → Update External State Truthfully
  → Detect Drift & Calculate Constraints
  → Check Deterministic Authority (Confidence != Authority)
  → Reconcile
  → Actuate External APIs
  → Closed-Loop Read-Back Verify
  → Remain Continuously Responsible across Multiple External Events
```

---

## The Demo Scenario
Continuum continuously maintains a single long-running commitment:
> *"Attend my Cardiology Exam with Dr. Smith without violating protected commitments or required travel time."*

```text
CARDIOLOGY EXAM WITH DR. SMITH (intent_doctor_01)

14:00 Today
Initial commitment established.
     ↓
13:00 Today (External Email #1)
Notice: Dr. Smith has opened up early. Moved to 1:00 PM.
Autonomously reconciled: Google Calendar updated, travel buffers relocated, verified ✓
     ↓
15:30 Today (External Email #2)
Urgent update: Emergency procedure. Rescheduled to 3:30 PM - 4:30 PM today.
Conflict detected: Collides with protected Series A Investor Pitch (16:00–17:00 UTC).
Policy Guard: Refuses autonomous mutation (Confidence != Authority).
Human Escalation: NEEDS YOU card created. User approves reschedule draft.
Status: PENDING_EXTERNAL_CONFIRMATION (Unresolved!)
     ↓
09:00 Tomorrow (External Email #3)
Clinic replies: Confirmed for tomorrow at 9:00 AM.
Matched to SAME existing commitment intent_doctor_01.
Constraints recalculated: Google Calendar free for tomorrow morning.
Calendar reconciled: Appointment moved to tomorrow 09:00, travel buffers relocated, obsolete buffers cleaned up.
Protected Investor Pitch confirmed unmodified.
Closed-Loop Read-Back Verification: PASSED.
Final Status: RESOLVED ✓
```

---

## What Makes Continuum Different
1. **Persistent Desired State:** The unit of autonomy is a persistent human intention, not an ephemeral task.
2. **Deterministic Authority Boundary (`confidence != authority`):** Even with 100% LLM certainty, Continuum strictly refuses autonomous mutations when protected multi-party commitments are affected.
3. **Closed-Loop Verification:** Never trusts write responses; executes independent, separate read-back GET queries to verify external reality matches the target state before declaring resolution.
4. **Event-Driven Unattended Autonomy:** Operates via real-time Cloud Pub/Sub push webhooks—zero user prompts required.
5. **Multi-Event Intention Survival:** Late-arriving confirmation emails link to the existing unresolved commitment rather than spawning duplicate tasks.

---

## Architecture

```text
                                  EXTERNAL WORLD
                                        │
                                  ┌─────┴─────┐
                                  │   Gmail   │ (Real User Mailbox)
                                  └─────┬─────┘
                                        │ Push Webhook (Cloud Pub/Sub)
                                        ▼
                         ┌─────────────────────────────┐
                         │    Gmail Event Boundary     │ (Token Bucket & Idempotency)
                         └──────────────┬──────────────┘
                                        │ Raw Email Content
                                        ▼
                         ┌─────────────────────────────┐
                         │   Gemini 3.5+ Interpretation│ (Structured Fact Extraction)
                         └──────────────┬──────────────┘
                                        │ ExtractedEventFact
                                        ▼
                         ┌─────────────────────────────┐
                         │  Persistent State Repository│ (Commitments & Lineage)
                         └──────────────┬──────────────┘
                                        │
                                        ▼
                       ┌─────────────────────────────────┐
                       │   Deterministic Invariant &     │
                       │     Reconciliation Engine       │
                       └───────┬─────────────────┬───────┘
                               │                 │
                Constraint Evaluation       Policy Guard
             (Travel & Protected Overlap)   (confidence != authority)
                               │                 │
                               └────────┬────────┘
                                        │ ActionPlan & Decision
                                        ▼
                            [Autonomous Authority?]
                                  /         \
                              YES             NO
                              /                 \
                             ▼                   ▼
                  ┌─────────────────────┐  ┌───────────────────┐
                  │ Google Calendar API │  │  Needs You Card   │
                  │ (Actuator Mutation) │  │ (Human Escalation)│
                  └──────────┬──────────┘  └───────────────────┘
                             │
                             ▼ Direct Fresh GET
                  ┌─────────────────────┐
                  │ Closed-Loop Verifier│
                  │ (External State Sync│
                  └──────────┬──────────┘
                             │ State Verified == Desired State
                             ▼
                  ┌─────────────────────┐
                  │   Audit Ledger &    │
                  │  Intention Lineage  │ (RESOLVED ✓)
                  └─────────────────────┘
```

---

## Google Technology Used
- **Gemini 3.5+ (`gemini-2.5-flash`):** Zero-shot semantic extraction converting unstructured emails into structured temporal facts with strict JSON schema adherence.
- **Google GenAI SDK:** Official Python client for Gemini.
- **Google Cloud Run:** Serverless container hosting the Continuum ingress API and autonomous reconciliation daemon.
- **Google Cloud Pub/Sub:** Real-time push webhooks for Gmail mailbox history notifications.
- **Google Cloud Firestore:** Distributed state persistence and atomic lease locks for multi-worker concurrency.
- **Google Secret Manager:** Secure token and API key storage.
- **Gmail & Google Calendar REST APIs:** Live mailbox monitoring, calendar actuation, and independent read-back verification.

---

## Repository Structure
```text
continuum/
├── src/continuum/
│   ├── actuators/             # Calendar API adapter & closed-loop read-back verifier
│   ├── engine/                # Deterministic invariant & constraint evaluation engine
│   ├── ingress/               # Gmail Pub/Sub webhook receiver & API boundaries
│   ├── models/                # Pydantic schemas (Commitment, Fact, Decision, Audit)
│   ├── policy/                # Deterministic Policy Guard (confidence != authority)
│   ├── semantic/              # Gemini 3.5+ structured fact extractor
│   ├── storage/               # Durable JSON & Firestore state repositories
│   ├── daemon.py              # Autonomous unattended monitoring daemon
│   └── demo.py                # Pre-demo diagnostic health check & state prep CLI
├── tests/                     # 102 automated hermetic unit & integration tests
├── scripts/                   # Live verification and Cloud Run deployment scripts
├── docs/                      # Architecture, specifications, and submission docs
├── Dockerfile                 # Cloud Run deployment container
└── .env.example               # Environment variables template
```

---

## Quick Start & Local Setup

### 1. Prerequisites
- Python 3.11+
- [uv](https://github.com/astral-sh/uv) or `pip`

### 2. Installation
```bash
git clone https://github.com/Elie1Z/Continuum.git
cd Continuum
pip install -e .
```

### 3. Environment Configuration
Copy the template and configure your keys:
```bash
cp .env.example .env
```

### 4. Run Automated Test Suite (102 Tests)
```bash
pytest tests/ -v
```

### 5. Run Pre-Demo Diagnostic Health Check
```bash
python -m continuum.demo health
```

### 6. Launch the Interactive Dashboard
```bash
uvicorn continuum.server:app --reload --port 8080
```
Open [http://localhost:8080](http://localhost:8080) to inspect active commitments, trigger demo events, and view the live intention lifecycle timeline.

---

## Google Cloud Deployment

### Deploy to Cloud Run
```bash
bash scripts/deploy_cloud_run.sh
```
This builds the container, pushes to Google Artifact Registry, and deploys a serverless Cloud Run service wired to Google Cloud Pub/Sub.

---

## Safety Model: `confidence != authority`
Continuum enforces strict separation between **understanding** and **permission**:
- **Understanding (Probabilistic):** Gemini 3.5+ extracts what happened and proposes candidate actions.
- **Authority (Deterministic):** Downstream Policy Guard evaluates whether the action touches protected multi-party meetings, modifies external attendees, or performs unapproved communications. If authority is lacking, Continuum halts autonomous mutation and escalates to human approval.

---

## Current Limitations & Future Direction
- **Current Scope:** Optimized for calendar commitments, travel buffers, and email-triggered schedule updates.
- **Future Direction:** Expanding to multi-agent family/team calendar synchronization and autonomous vendor negotiations within user-defined constraint envelopes.

---

## License
Apache 2.0
