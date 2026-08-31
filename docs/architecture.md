# Continuum Architecture Specification

```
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

## 1. System Components

### 1.1 Ingress & Boundary Layer (`continuum.ingress`)
- **Pub/Sub Push Receiver (`/api/v1/ingress/gmail/pubsub`):** Receives real-time Google Cloud Pub/Sub push notifications for mailbox history events with strict HTTP 200 / 503 retry semantics.
- **Gmail Client & Normalizer (`continuum.ingress.gmail`):** Fetches message payloads via OAuth2, extracts MIME text/plain and text/html parts, and deduplicates via SHA-256 content leases.
- **Interactive Simulator (`/api/v1/ingress/event`):** Judge/testing ingestion endpoint allowing event injection without requiring personal OAuth tokens.

### 1.2 Semantic Extraction (`continuum.semantic`)
- **Gemini 3.5+ (`gemini-2.5-flash`):** Interprets unstructured messages using Google GenAI SDK and structured JSON schemas, extracting definitive reschedule facts, sender entities, timezones, and rationale.
- **Timezone Normalization (`continuum.temporal`):** Resolves relative temporal references (*"tomorrow at 9:00 AM"*) relative to message receipt timestamps and user timezones.

### 1.3 Invariant & Constraint Engine (`continuum.engine`)
- **Deterministic Multi-Event Matcher:** Resolves incoming facts to persistent commitments (`intent_doctor_01`), failing closed if ambiguous matches exist.
- **Buffer & Conflict Mathematics:** Calculates travel windows (e.g. 30-minute pre-travel and post-travel) and computes timeline intersections against existing calendar events.

### 1.4 Policy Guard (`continuum.policy`)
- **`confidence != authority`:** Enforces deterministic security rules. Regardless of model certainty, autonomous mutations are strictly refused if an action affects protected external meetings (`Series A Investor Pitch`) or involves outbound communication.

### 1.5 Actuators & Verifier (`continuum.actuators`)
- **Google Calendar REST API v3 Adapter:** Updates appointment times and idempotently relocates travel buffers while safely removing obsolete ones.
- **Closed-Loop Verifier:** Executes direct, independent `GET` queries against external APIs to confirm reality matches the desired outcome before marking intentions `RESOLVED`.

### 1.6 Storage & Persistence (`continuum.storage`)
- **State Repositories:** Supports `DurableJsonStateRepository` (local/offline) and `FirestoreStateRepository` (Google Cloud production).
- **Audit Ledger:** Immutable append-only record of all reconciliations, causal traces, and human decisions.
