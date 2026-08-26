"""Phase 3 Regression Tests: Gemini failure modes, error status reporting, and secret protection."""

import pytest
import os
from unittest.mock import MagicMock, patch
from datetime import datetime, timezone, timedelta

from continuum.semantic.extractor import SemanticExtractor, GeminiExtractionError
from continuum.credentials import redact_secret
from continuum.telemetry import StructuredTelemetry
from continuum.pipeline import ReconciliationPipeline
from continuum.storage.repository import InMemoryStateRepository
from continuum.actuators.calendar import InMemoryCalendarAdapter
from continuum.models.schemas import Commitment, CalendarEvent
from continuum.models.state import IntentionStatus
from continuum.ingress.gmail.source import GmailEventSource
from continuum.ingress.gmail.client import MockGmailClient


def test_live_mode_gemini_failure_fails_fast_without_mock_fallback():
    """Ensure CONTINUUM_MODE=live raises GeminiExtractionError on API failure rather than silently using mock parser."""
    os.environ["CONTINUUM_MODE"] = "live"
    try:
        extractor = SemanticExtractor(api_key="fake_key_for_test")
        # Mock client to simulate 404 Not Found from Gemini API
        mock_client = MagicMock()
        mock_client.models.generate_content.side_effect = RuntimeError("404 Not Found: Model gemini-2.0-flash is not found.")
        extractor.client = mock_client

        with pytest.raises(GeminiExtractionError) as exc_info:
            extractor.extract_fact(
                raw_message="Cardiology Exam moved to 1:00 PM today.",
                message_id="msg_live_fail",
            )

        assert "Silent fallback to hardcoded parser is forbidden in live mode" in str(exc_info.value)
    finally:
        os.environ["CONTINUUM_MODE"] = "test"


def test_failed_gemini_inference_does_not_mutate_calendar():
    """Ensure that if Gemini extraction fails, the pipeline aborts without mutating Google Calendar."""
    now = datetime(2026, 8, 26, 14, 0, tzinfo=timezone.utc)
    event = CalendarEvent(id="evt_cal_guard", summary="Cardiology Exam", start_time=now, end_time=now + timedelta(hours=1))
    cal = InMemoryCalendarAdapter([event])
    repo = InMemoryStateRepository()

    comm = Commitment(
        id="intent_guard",
        title="Cardiology Exam",
        anchor_event_id="evt_cal_guard",
        current_start=now,
        current_end=now + timedelta(hours=1),
        status=IntentionStatus.RECONCILED,
    )
    repo.save_commitment(comm)

    pipe = ReconciliationPipeline(repository=repo, calendar_adapter=cal)

    # Force extractor to fail
    pipe.semantic_extractor.extract_fact = MagicMock(side_effect=GeminiExtractionError("Model unavailable"))

    result = pipe.process_incoming_event(
        source_message_id="msg_fail_1",
        raw_message_text="Cardiology Exam moved to 1:00 PM today.",
    )

    # Status must reflect failure (either non-retryable PROCESSING_FAILED or transient FAILED_RETRYABLE)
    assert result["success"] is False
    assert result["status"] in ("PROCESSING_FAILED", "FAILED_RETRYABLE")

    # Verify Calendar was NOT mutated
    after_event = cal.get_event("evt_cal_guard")
    assert after_event.start_time == now, "Calendar must not be mutated on extraction failure!"


def test_failed_gemini_inference_reports_processing_failed_not_processed():
    """Ensure handle_pubsub_push reports PROCESSING_FAILED when extraction fails, never PROCESSED."""
    now = datetime(2026, 8, 26, 14, 0, tzinfo=timezone.utc)
    event = CalendarEvent(id="evt_batch", summary="Cardiology Exam", start_time=now, end_time=now + timedelta(hours=1))
    cal = InMemoryCalendarAdapter([event])
    repo = InMemoryStateRepository()

    pipe = ReconciliationPipeline(repository=repo, calendar_adapter=cal)
    pipe.semantic_extractor.extract_fact = MagicMock(side_effect=GeminiExtractionError("404 Not Found"))

    gmail = MockGmailClient()
    source = GmailEventSource(pipeline=pipe, gmail_client=gmail)

    email = "test@example.com"
    # Seed baseline
    source.checkpoint_manager.save_checkpoint(email, "1000")

    # Add email to mock
    h = gmail.add_simulated_email("msg_fail_2", "Clinic", "Rescheduled", "Cardiology Exam moved to 1:00 PM.")

    import base64
    import json
    data = base64.b64encode(json.dumps({"emailAddress": email, "historyId": h}).encode()).decode()
    payload = {"message": {"messageId": "msg_ps_fail", "data": data}}

    res = source.handle_pubsub_push(payload)

    # Batch status must be PROCESSING_FAILED, NOT PROCESSED!
    assert res["success"] is False
    assert res["status"] == "PROCESSING_FAILED"


def test_telemetry_and_logs_never_expose_secrets():
    """Ensure API keys and tokens are redacted before emitting telemetry."""
    secret = "AIzaSyD-1234567890abcdef"
    redacted = redact_secret(secret)
    assert secret not in redacted
    assert redacted.startswith("AIzaSy...")

    # Test StructuredTelemetry sanitization
    sanitized = StructuredTelemetry._sanitize({"api_key": secret, "safe_field": "public_data"})
    assert sanitized["api_key"] == "***REDACTED***"
    assert sanitized["safe_field"] == "public_data"
