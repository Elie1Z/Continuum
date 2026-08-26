"""Phase 2 test suite: Real Gmail push notifications, history checkpointing, and Pub/Sub integration."""

import base64
import json
import pytest
from datetime import datetime, timezone

from continuum.models.schemas import Commitment, Requirement, CalendarEvent
from continuum.models.state import IntentionStatus
from continuum.actuators.calendar import InMemoryCalendarAdapter
from continuum.storage.repository import InMemoryStateRepository
from continuum.pipeline import ReconciliationPipeline
from continuum.ingress.gmail.client import MockGmailClient
from continuum.ingress.gmail.checkpoint import GmailHistoryCheckpointManager
from continuum.ingress.gmail.mime import parse_gmail_message, extract_body_from_payload, strip_html_tags
from continuum.ingress.gmail.source import GmailEventSource
from continuum.ingress.events import NormalizedEvent


@pytest.fixture
def ref_date():
    return datetime(2026, 8, 25, 12, 0, 0, tzinfo=timezone.utc)


@pytest.fixture
def baseline_setup(ref_date):
    """Sets up a complete hermetic pipeline with mock Gmail, in-memory repository, and mock Calendar."""
    cal_event = CalendarEvent(
        id="gcal_dr_smith_exam",
        summary="Cardiology Exam with Dr. Smith",
        start_time=datetime(2026, 8, 25, 14, 0, 0, tzinfo=timezone.utc),
        end_time=datetime(2026, 8, 25, 15, 0, 0, tzinfo=timezone.utc),
        is_solo_flexible=False,
        attendees_count=2,
    )
    calendar = InMemoryCalendarAdapter([cal_event])
    repo = InMemoryStateRepository()

    commitment = Commitment(
        id="intent_cardiology_dr_smith",
        title="Cardiology Exam with Dr. Smith",
        anchor_event_id="gcal_dr_smith_exam",
        current_start=datetime(2026, 8, 25, 14, 0, 0, tzinfo=timezone.utc),
        current_end=datetime(2026, 8, 25, 15, 0, 0, tzinfo=timezone.utc),
        status=IntentionStatus.RECONCILED,
        entity_aliases=["Dr. Smith", "Cardiology"],
    )
    req = Requirement(commitment_id=commitment.id, pre_buffer_minutes=30, post_buffer_minutes=30)
    repo.save_commitment(commitment)
    repo.save_requirement(req)

    pipeline = ReconciliationPipeline(repository=repo, calendar_adapter=calendar)
    gmail_client = MockGmailClient()
    checkpoint_mgr = GmailHistoryCheckpointManager(repo)
    source = GmailEventSource(pipeline=pipeline, gmail_client=gmail_client, checkpoint_manager=checkpoint_mgr)

    return {
        "pipeline": pipeline,
        "calendar": calendar,
        "repo": repo,
        "commitment": commitment,
        "gmail_client": gmail_client,
        "checkpoint_mgr": checkpoint_mgr,
        "source": source,
    }


def make_pubsub_payload(email: str, history_id: int, message_id: str = "pubsub_001") -> dict:
    """Helper to build a Google Cloud Pub/Sub push HTTP payload."""
    data_dict = {"emailAddress": email, "historyId": history_id}
    data_json = json.dumps(data_dict)
    data_b64 = base64.b64encode(data_json.encode("utf-8")).decode("utf-8")
    return {
        "message": {
            "data": data_b64,
            "messageId": message_id,
            "publishTime": "2026-08-26T10:00:00.000Z",
        },
        "subscription": "projects/continuum-hackathon/subscriptions/continuum-gmail-push",
    }


# Test 1: Valid Pub/Sub Gmail notification decoding
def test_valid_pubsub_decoding(baseline_setup):
    source = baseline_setup["source"]
    payload = make_pubsub_payload("user@gmail.com", 1005)
    result = source.handle_pubsub_push(payload)
    assert result["success"] is True
    assert result["email"] == "user@gmail.com"


# Test 2: Invalid Pub/Sub payload fails safely
def test_invalid_pubsub_fails_safely(baseline_setup):
    source = baseline_setup["source"]
    # Missing 'message' key
    res1 = source.handle_pubsub_push({"wrong": "format"})
    assert res1["success"] is False
    assert res1["status"] == "INVALID_PUBSUB_PAYLOAD"

    # Corrupted base64 data
    res2 = source.handle_pubsub_push({"message": {"data": "not-valid-base64!@#$"}})
    assert res2["success"] is False
    assert res2["status"] == "INVALID_NOTIFICATION_DATA"


# Test 3: Gmail history checkpoint loads correctly
def test_gmail_history_checkpoint_loads(baseline_setup):
    chk = baseline_setup["checkpoint_mgr"]
    email = "test@domain.com"
    assert chk.get_last_history_id(email) is None

    chk.save_checkpoint(email, "54321", watch_expiration=1787800000)
    assert chk.get_last_history_id(email) == "54321"

    chk.advance_checkpoint(email, "54322")
    assert chk.get_last_history_id(email) == "54322"


# Test 4: history.list returns a new message
def test_history_list_returns_new_message(baseline_setup):
    client = baseline_setup["gmail_client"]
    new_hid = client.add_simulated_email(
        message_id="msg_101",
        sender="clinic@med.org",
        subject="Reschedule",
        body_text="Your appointment is moved to 1:00 PM.",
    )
    records = client.list_history(start_history_id="1000")
    assert len(records) >= 1
    assert records[0]["messagesAdded"][0]["message"]["id"] == "msg_101"


# Test 5: Gmail message is fetched and normalized correctly
def test_gmail_message_fetched_and_normalized(baseline_setup):
    client = baseline_setup["gmail_client"]
    client.add_simulated_email(
        message_id="msg_norm_1",
        sender="Clinic <reception@clinic.org>",
        subject="Appointment moved",
        body_text="Your exam has been moved from 2:00 PM to 1:00 PM today.",
    )
    raw_msg = client.get_message("msg_norm_1")
    norm_event = parse_gmail_message(raw_msg)

    assert isinstance(norm_event, NormalizedEvent)
    assert norm_event.source == "gmail"
    assert norm_event.source_event_id == "msg_norm_1"
    assert norm_event.sender == "Clinic <reception@clinic.org>"
    assert "moved from 2:00 PM to 1:00 PM" in norm_event.body


# Test 6: HTML/plain-text body extraction works for demo messages
def test_html_and_plaintext_body_extraction(baseline_setup):
    client = baseline_setup["gmail_client"]
    # Add an HTML-only email
    html_body = "<html><body><p>Notice: Dr. Smith's appointment is <b>moved to 1:00 PM</b>.</p></body></html>"
    client.add_simulated_email(
        message_id="msg_html_1",
        sender="clinic@med.org",
        subject="HTML Notice",
        body_text=html_body,
        is_html=True,
    )
    raw_msg = client.get_message("msg_html_1")
    norm_event = parse_gmail_message(raw_msg)
    assert "<p>" not in norm_event.body
    assert "moved to 1:00 PM" in norm_event.body


# Test 7: Gmail event enters the existing ingestion boundary
def test_gmail_event_enters_existing_ingestion(baseline_setup):
    pipeline = baseline_setup["pipeline"]
    norm_event = NormalizedEvent(
        source="gmail",
        source_event_id="msg_test_ingest",
        sender="Clinic Reception",
        subject="Reschedule",
        body="Your Cardiology Exam has been moved from 2:00 PM to 1:00 PM today.",
    )
    res = pipeline.process_normalized_event(norm_event)
    assert res["status"] == "RESOLVED"
    assert res["success"] is True


# Test 8: Same Gmail message received twice executes only once
def test_duplicate_gmail_message_executes_once(baseline_setup):
    pipeline = baseline_setup["pipeline"]
    norm_event = NormalizedEvent(
        source="gmail",
        source_event_id="msg_duplicate_msg",
        sender="Clinic Reception",
        subject="Reschedule",
        body="Your Cardiology Exam has been moved from 2:00 PM to 1:00 PM today.",
    )
    res1 = pipeline.process_normalized_event(norm_event)
    assert res1["success"] is True
    assert res1["status"] == "RESOLVED"

    # Second delivery
    res2 = pipeline.process_normalized_event(norm_event)
    assert res2["success"] is False
    assert res2["status"] == "DUPLICATE_IGNORED"


# Test 9: Multiple Gmail history records are processed correctly
def test_multiple_gmail_history_records(baseline_setup):
    source = baseline_setup["source"]
    client = baseline_setup["gmail_client"]
    email = "alex@company.com"

    # Baseline checkpoint
    source.handle_pubsub_push(make_pubsub_payload(email, 1000, "ps_init"))

    # Add 2 messages
    h1 = client.add_simulated_email("m1", "Clinic", "Update", "General info")
    h2 = client.add_simulated_email("m2", "Clinic", "Reschedule", "Cardiology Exam moved to 1:00 PM today.")

    res = source.handle_pubsub_push(make_pubsub_payload(email, h2, "ps_batch"))
    assert res["success"] is True
    assert res["messages_found"] == 2


# Test 10: Non-relevant email does not mutate commitments
def test_non_relevant_email_does_not_mutate_commitments(baseline_setup):
    source = baseline_setup["source"]
    client = baseline_setup["gmail_client"]
    repo = baseline_setup["repo"]
    email = "alex@company.com"

    # Baseline checkpoint
    source.handle_pubsub_push(make_pubsub_payload(email, 1000, "ps_init"))

    # Add non-relevant email (e.g. newsletter)
    h1 = client.add_simulated_email(
        message_id="msg_spam",
        sender="news@retailer.com",
        subject="50% off all shoes today only!",
        body_text="Check out our summer catalog and discounts.",
    )
    res = source.handle_pubsub_push(make_pubsub_payload(email, h1, "ps_spam"))
    assert res["success"] is True
    assert res["results"][0]["status"] == "FILTERED_NON_SCHEDULE_EMAIL"

    # Verify commitment was not altered
    comm = repo.get_commitment("intent_cardiology_dr_smith")
    assert comm.current_start.hour == 14  # Still original 14:00


# Test 11: Gmail API failure does not mutate Calendar
def test_gmail_api_failure_does_not_mutate_calendar(baseline_setup):
    source = baseline_setup["source"]
    client = baseline_setup["gmail_client"]
    cal = baseline_setup["calendar"]
    email = "alex@company.com"

    source.handle_pubsub_push(make_pubsub_payload(email, 1000, "ps_init"))
    client.add_simulated_email("m_err", "Clinic", "Reschedule", "Moved to 1:00 PM.")
    client.simulate_api_error = True

    res = source.handle_pubsub_push(make_pubsub_payload(email, 1001, "ps_fail"))
    assert res["success"] is False
    assert res["status"] == "GMAIL_API_FAILURE"

    # Calendar unaffected
    cal_event = cal.get_event("gcal_dr_smith_exam")
    assert cal_event.start_time.hour == 14


# Test 12: Invalid/expired history checkpoint fails safely
def test_expired_history_fails_safely(baseline_setup):
    source = baseline_setup["source"]
    client = baseline_setup["gmail_client"]
    email = "alex@company.com"

    source.handle_pubsub_push(make_pubsub_payload(email, 1000, "ps_init"))
    client.simulate_expired_history = True

    res = source.handle_pubsub_push(make_pubsub_payload(email, 1050, "ps_expired"))
    assert res["success"] is False
    assert res["status"] == "HISTORY_EXPIRED_RESYNCHRONIZED"
    assert res["recovery"]["recovered"] is True


# Test 13: Pub/Sub duplicate delivery does not duplicate reconciliation
def test_pubsub_duplicate_delivery_ignored(baseline_setup):
    source = baseline_setup["source"]
    client = baseline_setup["gmail_client"]
    email = "alex@company.com"

    source.handle_pubsub_push(make_pubsub_payload(email, 1000, "ps_init"))
    h = client.add_simulated_email("m_dup", "Clinic", "Reschedule", "Cardiology Exam moved to 1:00 PM.")

    res1 = source.handle_pubsub_push(make_pubsub_payload(email, h, "ps_repeat_id"))
    assert res1["success"] is True

    # Same Pub/Sub message delivered again
    res2 = source.handle_pubsub_push(make_pubsub_payload(email, h, "ps_repeat_id"))
    assert res2["success"] is False
    assert res2["status"] == "DUPLICATE_PUBSUB_IGNORED"


# Test 14: Successful Gmail event reaches the existing verified Calendar reconciliation pipeline
def test_successful_gmail_event_reconciliation(baseline_setup):
    source = baseline_setup["source"]
    client = baseline_setup["gmail_client"]
    cal = baseline_setup["calendar"]
    repo = baseline_setup["repo"]
    email = "alex@company.com"

    # 1. Initialize Baseline
    source.handle_pubsub_push(make_pubsub_payload(email, 1000, "ps_init"))

    # 2. Email arrives in Gmail
    h_new = client.add_simulated_email(
        message_id="msg_real_flow_1",
        sender="Clinic Reception <reception@cardiology-center.org>",
        subject="Cardiology Appointment Reschedule Notice",
        body_text="Notice: Dr. Smith's schedule has opened up early. Your Cardiology Exam has been moved from 2:00 PM to 1:00 PM today.",
    )

    # 3. Pub/Sub notification arrives
    res = source.handle_pubsub_push(make_pubsub_payload(email, h_new, "ps_live_flow"))
    assert res["success"] is True
    assert res["messages_found"] == 1

    recon_res = res["results"][0]["reconciliation"]
    assert recon_res["success"] is True
    assert recon_res["status"] == "RESOLVED"

    # 4. Independent Read-Back Verification on Calendar
    cal_event = cal.get_event("gcal_dr_smith_exam")
    assert cal_event.start_time.hour == 13
    assert cal_event.end_time.hour == 14
    assert cal_event.is_continuum_managed is True

    # 5. Check Commitment in storage
    comm = repo.get_commitment("intent_cardiology_dr_smith")
    assert comm.current_start.hour == 13
    assert comm.status == IntentionStatus.RESOLVED

    # 6. Audit Trail Verified
    audit = repo.get_audit_trail("intent_cardiology_dr_smith")
    assert len(audit) == 1
    assert audit[0].triggering_event["source_message_id"] == "msg_real_flow_1"
