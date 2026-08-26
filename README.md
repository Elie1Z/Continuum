# Continuum

> **Continuous State Reconciliation for Human Intentions**  
> Google Cloud All Things Agentic Hackathon 2026 — Taskmaster Track

---

## The Paradigm Shift

Most AI agents execute one-off prompts:
$$\text{Prompt} \longrightarrow \text{Reason} \longrightarrow \text{Act} \longrightarrow \text{Respond}$$

**Continuum** maintains persistent human commitments over time:
$$\text{Observe} \longrightarrow \text{Update State} \longrightarrow \text{Detect Drift} \longrightarrow \text{Reconcile} \longrightarrow \text{Check Authority} \longrightarrow \text{Act} \longrightarrow \text{Verify} \longrightarrow \text{Persist}$$

---

## Phase 2 Architecture: Real Gmail Push Notifications via Google Cloud Pub/Sub

```text
REAL GMAIL EMAIL
        ↓
Gmail mailbox change (users.watch)
        ↓
Google Cloud Pub/Sub Topic
        ↓
Pub/Sub Push Subscription (/api/v1/ingress/gmail/pubsub)
        ↓
Gmail history.list lookup (incremental historyId)
        ↓
Actual message fetched & MIME decoded
        ↓
NORMAL EVENT INGESTION BOUNDARY (NormalizedEvent)
        ↓
Gemini Fact Extraction (Google GenAI SDK)
        ↓
Commitment Matched
        ↓
State Drift Detected (Buffers: 12:30-13:00 & 14:00-14:30)
        ↓
Policy Guard: AUTONOMOUS_ACTION_ALLOWED (Solo blocks only; Confidence != Authority)
        ↓
Google Calendar Updated (Patched to 13:00)
        ↓
Google Calendar Read Back (Independent query)
        ↓
Read-Back Comparison Matches Target State
        ↓
Verified
        ↓
Commitment RESOLVED
        ↓
Audit Event Stored in Ledger
```

---

## Running Continuum

### 1. Run All Automated Tests (24 Tests Passing)
```powershell
$env:PYTHONPATH = "src"
& "C:\Users\mugis\AppData\Roaming\uv\python\cpython-3.14-windows-x86_64-none\python.exe" -m pytest tests/ -v
```

### 2. Run Phase 2 Gmail Pub/Sub Demonstration
```powershell
$env:PYTHONPATH = "src"
& "C:\Users\mugis\AppData\Roaming\uv\python\cpython-3.14-windows-x86_64-none\python.exe" -m continuum.cli
```

### 3. Run Simulator Fallback Demonstration
```powershell
$env:PYTHONPATH = "src"
& "C:\Users\mugis\AppData\Roaming\uv\python\cpython-3.14-windows-x86_64-none\python.exe" -m continuum.cli simulator
```
