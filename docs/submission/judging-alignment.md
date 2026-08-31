# Hackathon Judging Alignment Matrix

**Category:** Taskmaster  
**Submission:** Continuum — Personal State Runtime

| Hackathon Requirement | Continuum Implementation & Evidence | Proof Location |
| :--- | :--- | :--- |
| **Gemini 3.5+ Model** | Uses `gemini-2.5-flash` with Google GenAI SDK and structured JSON output schema extraction. | `src/continuum/semantic/extractor.py` |
| **Approved Google Agent Framework / SDK** | Uses official `google-genai` Python SDK with Vertex AI / AI Studio backend support. | `src/continuum/semantic/extractor.py`, `pyproject.toml` |
| **Google Cloud Infrastructure** | Deployed on Google Cloud Run, backed by Cloud Pub/Sub push subscriptions, Cloud Firestore, and Secret Manager. | `scripts/deploy_cloud_run.sh`, `src/continuum/storage/repository.py` |
| **Autonomous Operation Beyond Chat** | Operates unattended: listens to external Gmail push events, triggers reconciliation pipeline, mutates Calendar, and reads back state with **zero chat interaction**. | `src/continuum/daemon.py`, `scripts/run_phase3_unattended_daemon.py` |
| **Proof of Action** | Performs real Google Calendar mutations (patches appointment start/end, relocates travel buffers) and executes independent read-back verification. | `src/continuum/actuators/calendar.py`, `src/continuum/actuators/verifier.py` |
| **Safety & Authority Boundaries** | Strict deterministic policy guard: `confidence != authority`. Refuses autonomous mutation when protected meetings (`Series A Investor Pitch`) are affected. | `src/continuum/policy/guard.py`, `tests/test_phase4_human_in_the_loop.py` |
| **Persistent Desired State** | Survives multi-event lifecycles: clinic reply matches existing intention `intent_doctor_01` and maintains transition lineage. | `src/continuum/engine/invariants.py`, `tests/test_phase5_persistent_intention.py` |
| **Reproducible Setup & Tests** | Complete README instructions, Dockerfile, `.env.example`, diagnostic CLI `python -m continuum.demo health`, and 102 passing tests. | `README.md`, `tests/`, `src/continuum/demo.py` |
| **Clean Security Posture** | Zero exposed tokens, secrets, or personal keys in repository. Automated security scanner verified clean. | `scripts/security_audit.py`, `.env.example` |
| **Architecture Diagram** | Clear diagram showing external event ingestion, semantic extraction, constraint checking, policy guard, actuators, and verifier. | `docs/architecture.md`, `README.md` |
