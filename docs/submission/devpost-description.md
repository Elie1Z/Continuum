# Devpost Submission — Continuum

## Tagline
The Personal State Runtime: Continuous Autonomous Intent Reconciliation Across Real-World Commitments with Deterministic Authority Boundaries.

---

## Inspiration / Problem
Today, humans serve as the manual synchronization layer across their digital lives. When a doctor moves an appointment by email, an airline adjusts a flight time, or a client asks to meet 30 minutes earlier, the person must:
1. Notice the email.
2. Calculate the downstream impact on travel buffers, focus blocks, and other meetings.
3. Manually edit Google Calendar.
4. Reach back out to negotiate if a hard conflict arises.

Existing AI assistants only execute one-off **tasks** when prompted (*"Reschedule my 2 PM meeting"*). Once the prompt finishes, the agent dies. If the clinic later replies with a conflict or updates the time again, the agent is nowhere to be found.

**Continuum asks a fundamental question:**
> *What if AI maintained the persistent outcome (the human intention) instead of waiting for another prompt?*

---

## What Continuum Does
Continuum is an autonomous **Personal State Runtime**. It changes the unit of autonomy from a disposable task to a **persistent desired state**.

1. **Unattended Autonomous Ingress:** Monitors connected Gmail accounts via Cloud Pub/Sub push webhooks without requiring user prompts.
2. **Gemini 3.5+ Semantic Extraction:** Extracts structured event facts, definitive intentions, and relative times (*"tomorrow at 9:00 AM"*) with strict timezone awareness.
3. **Persistent Intention Tracking:** Understands that multiple emails across days belong to the **same underlying commitment** (`intent_cardiology_exam`), maintaining a complete transition lineage.
4. **Deterministic Authority Guard (`confidence != authority`):** Even when Gemini has 100% confidence, Continuum strictly refuses autonomous mutations if an action affects protected external commitments (`Series A Investor Pitch`).
5. **Human-in-the-Loop Escalation:** Generates concise decision cards (`NEEDS YOU`) allowing the user to approve a scoped one-time draft with zero hallucinated slots.
6. **Closed-Loop Actuation & Verification:** Autonomously patches Google Calendar, relocates travel buffers, removes obsolete buffers, and independently reads back external state to confirm reality matches intent before marking the commitment `RESOLVED`.

---

## How We Built It
- **Language & Framework:** Python 3.11+, FastAPI, Pydantic v2, Google GenAI SDK.
- **AI Inference:** Gemini 3.5+ (`gemini-2.5-flash` with Vertex AI failover) utilizing structured output extraction schemas.
- **External Integrations:** Google Calendar REST API v3, Gmail REST API v1.
- **Cloud Infrastructure:** Google Cloud Run (serverless container hosting), Google Cloud Pub/Sub (push subscriptions), Google Cloud Firestore (distributed multi-worker state persistence), Google Secret Manager (credential security).
- **Quality & Reliability:** 102 comprehensive hermetic unit/integration tests with 100% pass rate.

---

## Google Technologies Used
- **Gemini 3.5+ (`gemini-2.5-flash`):** Zero-shot structured semantic fact extraction.
- **Google GenAI SDK:** Official Python client library for Gemini.
- **Google Cloud Run:** Serverless container runtime hosting the Continuum daemon and ingress boundary.
- **Google Cloud Pub/Sub:** Real-time push webhook delivery for Gmail mailbox history notifications.
- **Google Cloud Firestore:** Distributed state persistence and atomic lease locks for multi-worker concurrency.
- **Google Secret Manager:** Secure credential storage for OAuth tokens and API keys.
- **Gmail API & Google Calendar API:** Real-time live mailbox monitoring and calendar actuation.

---

## Challenges We Ran Into
1. **Confidence vs. Authority Inversion:** LLMs are naturally eager to execute any solution they generate. We had to architect a completely deterministic **Policy Guard** that runs downstream of the LLM to mathematically enforce authority boundaries.
2. **Buffer Idempotency & Relocation:** Moving an appointment to a new date required identifying and updating Continuum-managed travel buffers while strictly preserving unrelated user events and protected meetings.
3. **Multi-Turn Intention Survival:** Ensuring that confirmation emails received hours or days later match the original unresolved intention rather than creating duplicate commitments.

---

## Accomplishments We're Proud Of
- Proving a live, unedited autonomous reconciliation loop: **Real Gmail change $\to$ Push event $\to$ Gemini interpretation $\to$ Calendar mutation $\to$ Independent read-back verification**, with **zero developer or user invocation**.
- Building a fail-closed authority model that knows when **NOT** to act when a protected investor meeting is at risk.
- Achieving **102/102 automated tests** passing in under 5 seconds.

---

## What We Learned
Autonomy is not about giving an LLM unbounded API access; it is about building deterministic invariant engines and closed-loop verifiers around model intelligence so humans can delegate outcomes with absolute peace of mind.

---

## What's Next
- **Multi-Calendar & Multi-Participant Sync:** Extending the constraint engine to coordinate multi-party family and team calendars.
- **Outbound Autonomous Negotiation:** Enabling authorized two-way clinic and vendor email negotiations within strict constraint envelopes.
