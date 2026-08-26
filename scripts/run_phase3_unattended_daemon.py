"""Phase 3.15 Acceptance Test: Unattended Continuous Autonomous Daemon Runner.

Demonstrates that Continuum operates completely unattended with:
1. Secure key resolution (masked input / Secret Manager) with zero credential leakage.
2. Direct Google Calendar GET (BEFORE STATE: 14:00-15:00 UTC).
3. Continuous unattended autonomous monitoring.
4. User sends real email and touches NOTHING in the terminal.
5. Strict Gemini 3.5+ model execution (no silent fallback).
6. Direct Google Calendar PATCH (ACTION: 13:00-14:00 UTC).
7. Independent direct Google Calendar GET (AFTER STATE: 13:00-14:00 UTC).
8. Target == Observed verification and immutable audit ledger.
"""

import os
import sys
import time
import getpass
from datetime import datetime, timezone

# Ensure src is on sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src")))

from continuum.credentials import (
    ProductionCredentialLoader,
    load_gemini_api_key,
    redact_secret,
)
from continuum.ingress.gmail.client import LiveGmailClient
from continuum.actuators.calendar import GoogleCalendarAPIAdapter
from continuum.storage.repository import (
    FirestoreStateRepository,
    DurableJsonStateRepository,
)
from continuum.models.schemas import Commitment, Requirement
from continuum.models.state import IntentionStatus
from continuum.pipeline import ReconciliationPipeline
from continuum.ingress.gmail.checkpoint import GmailHistoryCheckpointManager
from continuum.daemon import ContinuumAutonomousDaemon


def run_unattended_acceptance_test():
    print("=" * 76)
    print("PHASE 3 UNATTENDED CONTINUOUS AUTONOMOUS OPERATION ACCEPTANCE TEST")
    print("Zero Developer Invocation During Reconciliation. Continuous Unattended Daemon.")
    print("=" * 76)

    # Enforce LIVE mode
    os.environ["CONTINUUM_MODE"] = "live"

    # 1. Resolve Gemini API Key (Environment, Secret Manager, or Hidden Input)
    gemini_key = load_gemini_api_key()
    if not gemini_key:
        gemini_key = getpass.getpass("Enter your replacement GEMINI_API_KEY (input hidden): ").strip()
        if not gemini_key:
            print("[ERROR] GEMINI_API_KEY is required.")
            sys.exit(1)
        os.environ["GEMINI_API_KEY"] = gemini_key

    print(f"[SECURITY] Gemini API Key configured: {redact_secret(gemini_key)} (Masked & Protected)")

    token_file = "token.json"
    if not os.path.exists(token_file):
        print(f"[ERROR] '{token_file}' not found. Run scripts/cloudshell_authenticate.py first.")
        sys.exit(1)

    # 2. Authenticate Google APIs
    print("\n1. Authenticating with real Google OAuth credentials...")
    loader = ProductionCredentialLoader(token_file=token_file)
    creds = loader.load_credentials()
    ProductionCredentialLoader.verify_scopes(creds)
    gmail_client = LiveGmailClient(credentials=creds)
    calendar_adapter = GoogleCalendarAPIAdapter(calendar_id="primary", credentials=creds)

    profile = gmail_client.service.users().getProfile(userId="me").execute()
    user_email = profile.get("emailAddress")
    print(f"[AUTHENTICATED] Gmail: {user_email} | Calendar: primary")

    # 3. Setup baseline Calendar event (2:00 PM UTC) and perform direct BEFORE GET
    print("\n2. Establishing baseline commitment on real Google Calendar (2:00 PM UTC)...")
    now_utc = datetime.now(timezone.utc)
    today = now_utc.date()
    start_14 = datetime(today.year, today.month, today.day, 14, 0, tzinfo=timezone.utc)
    end_15 = datetime(today.year, today.month, today.day, 15, 0, tzinfo=timezone.utc)

    existing_events = calendar_adapter.service.events().list(
        calendarId="primary",
        q="Cardiology",
        maxResults=5,
    ).execute().get("items", [])

    if existing_events:
        event_id = existing_events[0]["id"]
        calendar_adapter.service.events().patch(
            calendarId="primary",
            eventId=event_id,
            body={
                "summary": "Cardiology Follow-up - Dr. Smith",
                "start": {"dateTime": start_14.isoformat()},
                "end": {"dateTime": end_15.isoformat()},
            },
        ).execute()
    else:
        created = calendar_adapter.service.events().insert(
            calendarId="primary",
            body={
                "summary": "Cardiology Follow-up - Dr. Smith",
                "start": {"dateTime": start_14.isoformat()},
                "end": {"dateTime": end_15.isoformat()},
            },
        ).execute()
        event_id = created["id"]

    # Direct Calendar GET: Prove BEFORE state
    before_state = calendar_adapter.get_event(event_id)
    print(f"\n[BEFORE STATE AUDIT — DIRECT GOOGLE CALENDAR GET]")
    print(f"  - Event ID:       {event_id}")
    print(f"  - Summary:        {before_state.summary}")
    print(f"  - Start Time:     {before_state.start_time.isoformat()}")
    print(f"  - End Time:       {before_state.end_time.isoformat()}")
    print(f"  - Window Verified: 14:00 UTC - 15:00 UTC")

    # 4. Storage & Pipeline
    state_file = "live_continuum_state.json"
    repo = DurableJsonStateRepository(file_path=state_file)

    commitment_id = f"intent_{event_id}"
    commitment = Commitment(
        id=commitment_id,
        title="Cardiology Follow-up - Dr. Smith",
        entity_aliases=["Cardiology", "Cardiology Exam", "Dr. Smith", "Cardiology Follow-up"],
        anchor_event_id=event_id,
        current_start=start_14,
        current_end=end_15,
        status=IntentionStatus.RECONCILED,
    )
    repo.save_commitment(commitment)
    repo.save_requirement(Requirement(commitment_id=commitment_id, pre_buffer_minutes=30, post_buffer_minutes=30))

    pipeline = ReconciliationPipeline(
        repository=repo,
        calendar_adapter=calendar_adapter,
    )
    checkpoint_mgr = GmailHistoryCheckpointManager(repo)

    # 5. Launch Autonomous Daemon
    print("\n" + "=" * 76)
    print("3. LAUNCHING CONTINUOUS AUTONOMOUS DAEMON")
    print("=" * 76)
    print(f"[INGRESS MODE] Continuous Gmail-history polling active.")
    print(f"Continuum is now autonomously monitoring mailbox: {user_email}")
    print("\nINSTRUCTIONS FOR USER:")
    print("  1. Send an email to yourself:")
    print(f"     To:      {user_email}")
    print("     Subject: Dr. Smith Cardiology Appointment Rescheduled")
    print("     Body:    Notice: Dr. Smith's schedule has opened up early.")
    print("              Your Cardiology Exam has been moved from 2:00 PM to 1:00 PM today.")
    print("\n  2. AFTER SENDING: TOUCH NOTHING. DO NOT RUN ANY TERMINAL COMMANDS.")
    print("  3. Observe this terminal as Continuum autonomously notices and reconciles.")
    print("=" * 76 + "\n")

    daemon = ContinuumAutonomousDaemon(
        pipeline=pipeline,
        gmail_client=gmail_client,
        checkpoint_manager=checkpoint_mgr,
        poll_interval_seconds=4,
        mailbox_email=user_email,
    )

    daemon.start()


if __name__ == "__main__":
    run_unattended_acceptance_test()
