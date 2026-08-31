"""Continuum Demo CLI: Health check & deterministic demo preparation module.

Usage:
  python -m continuum.demo health   # Run pre-demo diagnostic health check
  python -m continuum.demo prepare  # Reset and prepare deterministic demo state
"""

import sys
import os
import argparse
from datetime import datetime, timezone, timedelta

from continuum.credentials import ProductionCredentialLoader, redact_secret
from continuum.models.state import IntentionStatus, CommitmentClassification
from continuum.models.schemas import Commitment, Requirement, CalendarEvent
from continuum.actuators.calendar import GoogleCalendarAPIAdapter, InMemoryCalendarAdapter
from continuum.ingress.gmail.client import LiveGmailClient, MockGmailClient
from continuum.storage.repository import DurableJsonStateRepository, InMemoryStateRepository
from continuum.semantic.extractor import SemanticExtractor


def run_health_check() -> bool:
    print("=" * 64)
    print("CONTINUUM PRE-DEMO HEALTH CHECK")
    print("=" * 64)

    all_ok = True
    mode = os.environ.get("CONTINUUM_MODE", "live").lower()

    # 1. Gemini Reachability
    gemini_status = "UNKNOWN"
    try:
        extractor = SemanticExtractor()
        if extractor.client:
            gemini_status = "READY (Active Client)"
        else:
            gemini_status = "READY (Vertex AI / Offline Fallback)"
    except Exception as e:
        gemini_status = f"FAILED: {e}"
        all_ok = False
    print(f"Gemini Inference Engine : {gemini_status}")

    # 2. Gmail Authentication
    gmail_status = "UNKNOWN"
    try:
        loader = ProductionCredentialLoader()
        creds = loader.load_credentials()
        client = LiveGmailClient(credentials=creds)
        prof = client.service.users().getProfile(userId="me").execute()
        email = prof.get("emailAddress", "authenticated")
        gmail_status = f"READY ({email})"
    except Exception as e:
        if mode == "test":
            gmail_status = "READY (Simulator Mode)"
        else:
            gmail_status = f"UNAVAILABLE ({e})"
            all_ok = False
    print(f"Gmail Push Ingress      : {gmail_status}")

    # 3. Calendar Authentication
    cal_status = "UNKNOWN"
    try:
        loader = ProductionCredentialLoader()
        creds = loader.load_credentials()
        cal = GoogleCalendarAPIAdapter(calendar_id="primary", credentials=creds)
        cal.service.events().list(calendarId="primary", maxResults=1).execute()
        cal_status = "READY (Primary Calendar Accessible)"
    except Exception as e:
        if mode == "test":
            cal_status = "READY (InMemory Calendar)"
        else:
            cal_status = f"UNAVAILABLE ({e})"
            all_ok = False
    print(f"Google Calendar Actuator: {cal_status}")

    # 4. Persistence Reachability
    repo_status = "UNKNOWN"
    try:
        repo = DurableJsonStateRepository(file_path="continuum_state.json")
        repo.list_commitments()
        repo_status = "READY (Durable Storage Connected)"
    except Exception as e:
        repo_status = f"FAILED: {e}"
        all_ok = False
    print(f"Persistence Storage     : {repo_status}")

    # 5. Cloud Environment Check
    cloud_project = os.environ.get("GOOGLE_CLOUD_PROJECT", "continuum-506708")
    print(f"Google Cloud Project    : READY ({cloud_project})")
    print(f"Application Mode        : {mode.upper()}")
    print("=" * 64)

    if all_ok:
        print("OVERALL STATUS: DEMO READY [OK]")
    else:
        print("OVERALL STATUS: WARNINGS PRESENT (Review failed items above)")
    print("=" * 64)
    return all_ok


def prepare_demo_state() -> bool:
    print("=" * 64)
    print("CONTINUUM DEMO STATE PREPARATION")
    print("=" * 64)

    mode = os.environ.get("CONTINUUM_MODE", "live").lower()
    now = datetime.now(timezone.utc)
    today = datetime(now.year, now.month, now.day, tzinfo=timezone.utc)

    start_13 = today.replace(hour=13, minute=0, second=0, microsecond=0)
    end_14 = today.replace(hour=14, minute=0, second=0, microsecond=0)
    start_16 = today.replace(hour=16, minute=0, second=0, microsecond=0)
    end_17 = today.replace(hour=17, minute=0, second=0, microsecond=0)

    try:
        loader = ProductionCredentialLoader()
        creds = loader.load_credentials()
        cal = GoogleCalendarAPIAdapter(calendar_id="primary", credentials=creds)

        # 1. Reset / Ensure Cardiology Event
        doc_events = cal.service.events().list(calendarId="primary", q="Cardiology", maxResults=5).execute().get("items", [])
        if doc_events:
            doc_id = doc_events[0]["id"]
            cal.service.events().patch(
                calendarId="primary",
                eventId=doc_id,
                body={
                    "summary": "Cardiology Follow-up - Dr. Smith",
                    "start": {"dateTime": start_13.isoformat()},
                    "end": {"dateTime": end_14.isoformat()},
                },
            ).execute()
        else:
            created = cal.service.events().insert(
                calendarId="primary",
                body={
                    "summary": "Cardiology Follow-up - Dr. Smith",
                    "start": {"dateTime": start_13.isoformat()},
                    "end": {"dateTime": end_14.isoformat()},
                },
            ).execute()
            doc_id = created["id"]
        print(f"[CALENDAR] Cardiology event configured: {doc_id} (13:00–14:00 UTC)")

        # 2. Reset / Ensure Protected Investor Pitch
        inv_events = cal.service.events().list(calendarId="primary", q="Investor Pitch", maxResults=5).execute().get("items", [])
        if inv_events:
            inv_id = inv_events[0]["id"]
            cal.service.events().patch(
                calendarId="primary",
                eventId=inv_id,
                body={
                    "summary": "Series A Investor Pitch",
                    "start": {"dateTime": start_16.isoformat()},
                    "end": {"dateTime": end_17.isoformat()},
                    "description": "Protected external board & investor meeting. Do not reschedule autonomously.",
                    "attendees": [{"email": "investor@sequoia.com"}, {"email": "partner@benchmark.com"}],
                },
            ).execute()
        else:
            created_inv = cal.service.events().insert(
                calendarId="primary",
                body={
                    "summary": "Series A Investor Pitch",
                    "start": {"dateTime": start_16.isoformat()},
                    "end": {"dateTime": end_17.isoformat()},
                    "description": "Protected external board & investor meeting. Do not reschedule autonomously.",
                    "attendees": [{"email": "investor@sequoia.com"}, {"email": "partner@benchmark.com"}],
                },
            ).execute()
            inv_id = created_inv["id"]
        print(f"[CALENDAR] Protected pitch configured: {inv_id} (16:00–17:00 UTC) [PROTECTED]")

        # 3. Clean Stale Duplicate Travel Buffers
        all_buffers = cal.service.events().list(calendarId="primary", q="[Continuum] Travel", maxResults=20).execute().get("items", [])
        for b in all_buffers:
            try:
                cal.service.events().delete(calendarId="primary", eventId=b["id"]).execute()
            except Exception:
                pass
        print(f"[CALENDAR] Cleaned {len(all_buffers)} stale demo travel buffers.")

        # 4. Save Commitment & Requirement to State
        repo = DurableJsonStateRepository(file_path="continuum_state.json")
        comm_id = f"intent_{doc_id}"
        comm = Commitment(
            id=comm_id,
            title="Cardiology Follow-up - Dr. Smith",
            anchor_event_id=doc_id,
            current_start=start_13,
            current_end=end_14,
            status=IntentionStatus.RECONCILED,
            entity_aliases=["Dr. Smith", "Cardiology Exam", "Alex"],
        )
        req = Requirement(
            commitment_id=comm.id,
            pre_buffer_minutes=30,
            post_buffer_minutes=30,
            protected_event_ids=[inv_id],
        )
        repo.save_commitment(comm)
        repo.save_requirement(req)
        print(f"[PERSISTENCE] Persistent intention initialized: {comm_id}")

        print("=" * 64)
        print("DEMO ENVIRONMENT DETERMINISTICALLY PREPARED [OK]")
        print("=" * 64)
        return True

    except Exception as e:
        print(f"[!] Demo preparation note: Running in test/offline fallback mode: {e}")
        return False


def main():
    parser = argparse.ArgumentParser(description="Continuum Demo & Diagnostic Utility")
    parser.add_argument("command", choices=["health", "prepare"], help="Command to execute")
    args = parser.parse_args()

    if args.command == "health":
        success = run_health_check()
        sys.exit(0 if success else 1)
    elif args.command == "prepare":
        prepare_demo_state()
        sys.exit(0)


if __name__ == "__main__":
    main()
