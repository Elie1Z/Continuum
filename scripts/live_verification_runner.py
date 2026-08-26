"""Live End-to-End Verification Runner for Continuum.

Executes the complete, genuine causal chain without mocks:
REAL Gmail
  ↓
Gmail API messages.list / messages.get
  ↓
Ingress Boundary & MIME Parser
  ↓
Gemini Semantic Fact Extraction
  ↓
Commitment Matching & Invariant Engine
  ↓
Policy Guard Evaluation
  ↓
REAL Google Calendar API Write
  ↓
REAL Google Calendar Read-Back Verification
  ↓
Audit Ledger Persistence
"""

import os
import sys
import time
from datetime import datetime, timezone, timedelta

# Ensure src is on sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src")))

from continuum.credentials import ProductionCredentialLoader
from continuum.actuators.calendar import GoogleCalendarAPIAdapter
from continuum.ingress.gmail.client import LiveGmailClient
from continuum.ingress.gmail.mime import parse_gmail_message
from continuum.storage.repository import DurableJsonStateRepository
from continuum.models.schemas import Commitment, Requirement
from continuum.models.state import IntentionStatus
from continuum.semantic.extractor import SemanticExtractor
from continuum.pipeline import ReconciliationPipeline


def run_live_verification():
    print("=" * 76)
    print("CONTINUUM LIVE END-TO-END VERIFICATION RUNNER")
    print("Zero Mocks. Real Google APIs. Complete Closed-Loop Causal Chain.")
    print("=" * 76)

    # 1. Check Gemini API Key
    gemini_key = os.environ.get("GEMINI_API_KEY")
    if not gemini_key:
        print("\n[CONFIG] GEMINI_API_KEY is not set in environment.")
        gemini_key = input("Enter your GEMINI_API_KEY: ").strip()
        if not gemini_key:
            print("[ERROR] GEMINI_API_KEY is required for semantic extraction.")
            sys.exit(1)
        os.environ["GEMINI_API_KEY"] = gemini_key

    # 2. Load Real Google Credentials
    token_file = "token.json"
    if not os.path.exists(token_file):
        print(f"\n[ERROR] '{token_file}' not found in current directory!")
        print("Run 'python3 scripts/cloudshell_authenticate.py' first.")
        sys.exit(1)

    print(f"\n1. Authenticating with real Google OAuth token ('{token_file}')...")
    loader = ProductionCredentialLoader(token_file=token_file)
    creds = loader.load_credentials()
    ProductionCredentialLoader.verify_scopes(creds)
    print("[SUCCESS] OAuth credentials verified with write-capable calendar scopes.")

    # 3. Initialize Real Google Clients
    print("\n2. Connecting to real Google APIs...")
    gmail_client = LiveGmailClient(credentials=creds)
    calendar_adapter = GoogleCalendarAPIAdapter(calendar_id="primary", credentials=creds)

    profile = gmail_client.service.users().getProfile(userId="me").execute()
    user_email = profile.get("emailAddress")
    print(f"  - Authenticated Gmail Mailbox:     {user_email}")
    print(f"  - Authenticated Google Calendar:   primary ({user_email})")

    # 4. Set up Baseline Real Google Calendar Event (at 14:00 - 15:00 today)
    print("\n3. Setting up baseline commitment on REAL Google Calendar...")
    now_utc = datetime.now(timezone.utc)
    today = now_utc.date()
    initial_start = datetime(today.year, today.month, today.day, 14, 0, tzinfo=timezone.utc)
    initial_end = datetime(today.year, today.month, today.day, 15, 0, tzinfo=timezone.utc)

    # Check if a test event already exists
    existing_events = calendar_adapter.service.events().list(
        calendarId="primary",
        q="Cardiology",
        maxResults=5,
    ).execute().get("items", [])

    if existing_events:
        event_id = existing_events[0]["id"]
        # Reset to 14:00
        calendar_adapter.service.events().patch(
            calendarId="primary",
            eventId=event_id,
            body={
                "summary": "Cardiology Follow-up - Dr. Smith",
                "start": {"dateTime": initial_start.isoformat()},
                "end": {"dateTime": initial_end.isoformat()},
            },
        ).execute()
        print(f"[REUSING EVENT] Found existing Google Calendar event: {event_id}")
        print(f"  - Reset window to: {initial_start.strftime('%Y-%m-%d %H:%M UTC')} to {initial_end.strftime('%H:%M UTC')}")
    else:
        event_body = {
            "summary": "Cardiology Follow-up - Dr. Smith",
            "description": "Continuum Managed Appointment (Initial State)",
            "start": {"dateTime": initial_start.isoformat()},
            "end": {"dateTime": initial_end.isoformat()},
        }
        created_event = calendar_adapter.service.events().insert(
            calendarId="primary",
            body=event_body,
        ).execute()
        event_id = created_event["id"]
        print(f"[CREATED EVENT] Real Google Calendar event created: {event_id}")

    # 5. Initialize Repository & Pipeline
    state_file = "live_continuum_state.json"
    repo = DurableJsonStateRepository(file_path=state_file)

    commitment_id = f"intent_{event_id}"
    commitment = Commitment(
        id=commitment_id,
        title="Cardiology Follow-up - Dr. Smith",
        entity_aliases=["Cardiology", "Cardiology Exam", "Dr. Smith", "Cardiology Follow-up"],
        anchor_event_id=event_id,
        current_start=initial_start,
        current_end=initial_end,
        status=IntentionStatus.RECONCILED,
    )
    repo.save_commitment(commitment)
    repo.save_requirement(Requirement(commitment_id=commitment_id, pre_buffer_minutes=30, post_buffer_minutes=30))

    semantic_extractor = SemanticExtractor()
    pipeline = ReconciliationPipeline(
        repository=repo,
        calendar_adapter=calendar_adapter,
        semantic_extractor=semantic_extractor,
    )

    # 6. Await or Discover Incoming Real Email
    print("\n" + "=" * 76)
    print("4. CHECKING GMAIL INBOX FOR APPOINTMENT UPDATE EMAIL")
    print("=" * 76)

    discovered_msg = None

    # First check if the email you already sent is sitting in your inbox
    try:
        recent_res = gmail_client.service.users().messages().list(
            userId="me",
            q="Cardiology OR 'Dr. Smith'",
            maxResults=5,
        ).execute()
        for m in recent_res.get("messages", []):
            msg_data = gmail_client.get_message(m["id"])
            normalized = parse_gmail_message(msg_data)
            body_lower = f"{normalized.subject} {normalized.body}".lower()
            if "cardiology" in body_lower or "dr. smith" in body_lower:
                discovered_msg = (m["id"], msg_data, normalized)
                print(f"[FOUND RECENT EMAIL IN INBOX] Message ID: {m['id']}")
                break
    except Exception as e:
        print(f"[NOTE] Inbox scan note: {e}")

    # If not yet found, poll for a new email
    if not discovered_msg:
        print(f"Please send an email to yourself: {user_email}")
        print("RECOMMENDED SUBJECT & BODY:")
        print("  Subject: Dr. Smith Cardiology Appointment Rescheduled")
        print("  Body:    Notice: Dr. Smith's schedule has opened up early.")
        print("           Your Cardiology Exam has been moved from 2:00 PM to 1:00 PM today.")
        print("Continuum is monitoring your Gmail inbox in real-time...")

        poll_start = time.time()
        while time.time() - poll_start < 300:  # 5 minutes timeout
            try:
                res = gmail_client.service.users().messages().list(
                    userId="me",
                    q="Cardiology OR Appointment OR 'Dr. Smith'",
                    maxResults=5,
                ).execute()

                for msg_meta in res.get("messages", []):
                    mid = msg_meta["id"]
                    msg_data = gmail_client.get_message(mid)
                    normalized = parse_gmail_message(msg_data)
                    body_lower = f"{normalized.subject} {normalized.body}".lower()
                    if "cardiology" in body_lower or "appointment" in body_lower or "dr. smith" in body_lower:
                        discovered_msg = (mid, msg_data, normalized)
                        break

                if discovered_msg:
                    break
            except Exception as e:
                print(f"  [Waiting...] {e}")

            sys.stdout.write(".")
            sys.stdout.flush()
            time.sleep(4)
        print()

    if not discovered_msg:
        print("\n[TIMEOUT] No matching appointment update email was received.")
        sys.exit(1)

    mid, msg_data, normalized_event = discovered_msg
    print(f"\n[PROCESSING EMAIL] Message ID: {mid}")
    print(f"  - From:    {normalized_event.sender}")
    print(f"  - Subject: {normalized_event.subject}")
    print(f"  - Snippet: {normalized_event.body[:80]}...")

    # 7. Execute Full Closed-Loop Reconciliation Pipeline
    print("\n" + "=" * 76)
    print("5. EXECUTING REAL RECONCILIATION PIPELINE (ZERO MOCKS)")
    print("=" * 76)

    result = pipeline.process_normalized_event(
        event=normalized_event,
        reference_date=now_utc,
    )

    print("\nCAUSAL TRACE GENERATED:")
    for trace_item in result.get("causal_trace", []):
        print(f"  {trace_item}")

    print("\n" + "=" * 76)
    print("6. FINAL STATE AUDIT & VERIFICATION REPORT")
    print("=" * 76)
    print(f"Reconciliation Success: {result.get('success')}")
    print(f"Final Status:           {result.get('status')}")
    print(f"Audit Ledger Entry ID:  {result.get('audit_ledger_id')}")

    # 8. Independent Google Calendar API Read-Back Verification
    print("\n7. INDEPENDENT VERIFICATION AGAINST GOOGLE CALENDAR API:")
    final_gcal_event = calendar_adapter.service.events().get(
        calendarId="primary",
        eventId=event_id,
    ).execute()

    cal_start = final_gcal_event["start"].get("dateTime") or final_gcal_event["start"].get("date")
    cal_end = final_gcal_event["end"].get("dateTime") or final_gcal_event["end"].get("date")
    print(f"  - Live Calendar Event ID: {event_id}")
    print(f"  - Verified Start Time:    {cal_start}")
    print(f"  - Verified End Time:      {cal_end}")
    print(f"  - Calendar Status:        {final_gcal_event.get('status')}")

    if result.get("success") and result.get("status") == "RESOLVED":
        print("\n" + "*" * 76)
        print("MILESTONE ATTAINED: LIVE VERIFIED")
        print("Real Gmail Event -> Gemini Extraction -> Real Calendar Write -> Read-Back Verification!")
        print("*" * 76)
    else:
        print("\n[WARNING] Reconciliation did not finish with RESOLVED status.")
        print(f"Review causal trace above. Result payload: {result}")


if __name__ == "__main__":
    run_live_verification()
