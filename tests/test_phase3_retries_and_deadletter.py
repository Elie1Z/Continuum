"""Phase 3.6, 3.7, 3.8, and 3.9 Tests: Failure classification, Pub/Sub retries, dead letters, and human escalation."""

import pytest
from datetime import datetime, timezone, timedelta
from fastapi.testclient import TestClient

from continuum.storage.repository import InMemoryStateRepository
from continuum.actuators.calendar import InMemoryCalendarAdapter
from continuum.pipeline import ReconciliationPipeline
from continuum.ingress.gmail.source import GmailEventSource
from continuum.ingress.gmail.client import MockGmailClient
from continuum.ingress.boundary import create_app
from continuum.models.schemas import Commitment, Requirement
from continuum.models.state import IntentionStatus


@pytest.fixture
def setup_environment():
    repo = InMemoryStateRepository()
    cal = InMemoryCalendarAdapter([])
    pipe = ReconciliationPipeline(repository=repo, calendar_adapter=cal)
    gmail = MockGmailClient()
    source = GmailEventSource(pipeline=pipe, gmail_client=gmail)
    app = create_app(pipeline=pipe, gmail_event_source=source)
    client = TestClient(app)
    return repo, cal, pipe, gmail, source, client


def test_malformed_pubsub_payload_dead_letters_and_acknowledges(setup_environment):
    """Ensure malformed payload is saved to dead-letter store and acknowledged with HTTP 200 to prevent infinite retry loops."""
    repo, cal, pipe, gmail, source, client = setup_environment

    # Malformed payload missing 'message' field
    res = client.post("/api/v1/ingress/gmail/pubsub", json={"invalid": "payload"})
    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "INVALID_PUBSUB_PAYLOAD"
    assert data["is_retryable"] is False

    # Verify saved in dead-letter repository
    dead_letters = repo.list_dead_letters()
    assert len(dead_letters) == 1
    assert dead_letters[0]["source"] == "pubsub"


def test_transient_api_failure_raises_503_for_pubsub_retry(setup_environment, monkeypatch):
    """Ensure transient network/API error returns HTTP 503 to signal Pub/Sub to retry with backoff."""
    repo, cal, pipe, gmail, source, client = setup_environment

    # Mock list_history to simulate transient HTTP 503 error
    def _mock_list_history(*args, **kwargs):
        raise ConnectionError("503 Service Unavailable: transient network timeout")

    monkeypatch.setattr(gmail, "list_history", _mock_list_history)

    # Set baseline checkpoint so history is requested
    email = "user@example.com"
    source.checkpoint_manager.save_checkpoint(email, history_id="100")

    # Send Pub/Sub notification with higher historyId
    import base64
    import json
    data_str = base64.b64encode(json.dumps({"emailAddress": email, "historyId": 200}).encode()).decode()
    payload = {"message": {"messageId": "msg_transient_503", "data": data_str}}

    res = client.post("/api/v1/ingress/gmail/pubsub", json=payload)
    assert res.status_code == 503  # Must request retry from Pub/Sub


def test_non_definitive_event_escalates_to_human_approval(setup_environment):
    """Ensure tentative or non-definitive reschedule creates a PendingApproval record and sets ESCALATION_REQUIRED."""
    repo, cal, pipe, gmail, source, client = setup_environment

    now = datetime(2026, 8, 26, 14, 0, tzinfo=timezone.utc)
    comm = Commitment(
        id="intent_approval",
        title="Cardiology Exam",
        anchor_event_id="evt_appr",
        current_start=now,
        current_end=now + timedelta(hours=1),
        status=IntentionStatus.RECONCILED,
    )
    repo.save_commitment(comm)
    from continuum.models.schemas import CalendarEvent
    cal.events["evt_appr"] = CalendarEvent(id="evt_appr", summary="Cardiology Exam", start_time=now, end_time=now + timedelta(hours=1))

    # Send non-definitive inquiry email
    res = pipe.process_incoming_event(
        source_message_id="msg_non_def_1",
        raw_message_text="We may need to postpone your Cardiology Exam to around 3:30 PM if possible.",
    )

    assert res["success"] is False
    assert res["status"] == "ESCALATION_REQUIRED"
    assert res["action_class"] == "APPROVAL_REQUIRED"

    # Verify pending approval persisted
    approvals = repo.list_pending_approvals()
    assert len(approvals) == 1
    assert approvals[0].commitment_id == "intent_approval"
    assert approvals[0].status == "PENDING"

    # Test approval decision API
    decision_res = client.post(
        f"/api/v1/approvals/{approvals[0].id}/decide",
        json={"decision": "APPROVED", "reviewer_notes": "Patient agreed to 3:30 PM"},
    )
    assert decision_res.status_code == 200
    assert decision_res.json()["status"] == "APPROVED"

    # Verify status updated
    updated = repo.get_pending_approval(approvals[0].id)
    assert updated.status == "APPROVED"
