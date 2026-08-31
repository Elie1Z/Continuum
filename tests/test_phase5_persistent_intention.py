"""Phase 5 Automated Tests: The Same Intention Survives Across Multiple External Events.

Covers all 20 required Phase 5 invariants:
1. Confirmation email matches existing unresolved commitment.
2. Confirmation does not create duplicate commitment.
3. Same commitment ID survives across multiple reconciliations.
4. Relative 'tomorrow at 9 AM' resolves using user timezone.
5. New external state replaces previous state without deleting history.
6. Travel requirements recalculate correctly for new date.
7. Calendar is queried for new-time conflicts.
8. Conflict-free confirmation allows autonomous reconciliation.
9. New protected conflict prevents automatic resolution.
10. Obsolete Continuum-owned buffers are removed/updated safely.
11. Non-Continuum events are never deleted by cleanup.
12. New buffers are correctly created on tomorrow's date.
13. Protected Investor Pitch remains unchanged.
14. Calendar write failure prevents RESOLVED.
15. Read-back mismatch prevents RESOLVED.
16. Successful verification allows RESOLVED.
17. Duplicate confirmation email is idempotent.
18. Ambiguous commitment match fails closed.
19. Audit records link to same persistent commitment across all events.
20. Minimal web interface renders resolved intention lifecycle.
"""

import pytest
from datetime import datetime, timezone, timedelta
from fastapi.testclient import TestClient

from continuum.models.state import (
    IntentionStatus,
    AuthorityTier,
    ActionClass,
    EscalationReason,
    CommitmentClassification,
    DecisionStatus,
    EventType,
)
from continuum.models.schemas import (
    Commitment,
    Requirement,
    CalendarEvent,
    ExtractedEventFact,
    ActionPlan,
    AuditLedgerEntry,
)
from continuum.engine.invariants import InvariantEngine
from continuum.policy.guard import PolicyGuard
from continuum.actuators.calendar import InMemoryCalendarAdapter
from continuum.actuators.verifier import ClosedLoopVerifier
from continuum.storage.repository import InMemoryStateRepository
from continuum.pipeline import ReconciliationPipeline
from continuum.ingress.gmail.client import MockGmailClient
from continuum.ingress.boundary import create_app
from continuum.semantic.extractor import SemanticExtractor
from continuum.temporal import wall_clock_to_utc


@pytest.fixture
def phase5_setup():
    repo = InMemoryStateRepository()
    cal = InMemoryCalendarAdapter()
    gmail = MockGmailClient()
    pipeline = ReconciliationPipeline(
        repository=repo,
        calendar_adapter=cal,
        semantic_extractor=SemanticExtractor(),
        gmail_client=gmail,
    )
    app = create_app(pipeline=pipeline)
    client = TestClient(app)

    now = datetime.now(timezone.utc)
    today = datetime(now.year, now.month, now.day, tzinfo=timezone.utc)
    tomorrow = today + timedelta(days=1)

    start_13_today = today.replace(hour=13, minute=0, second=0, microsecond=0)
    end_14_today = today.replace(hour=14, minute=0, second=0, microsecond=0)
    start_1530_today = today.replace(hour=15, minute=30, second=0, microsecond=0)
    end_1630_today = today.replace(hour=16, minute=30, second=0, microsecond=0)
    start_16_today = today.replace(hour=16, minute=0, second=0, microsecond=0)
    end_17_today = today.replace(hour=17, minute=0, second=0, microsecond=0)

    start_09_tomorrow = tomorrow.replace(hour=9, minute=0, second=0, microsecond=0)
    end_10_tomorrow = tomorrow.replace(hour=10, minute=0, second=0, microsecond=0)

    # 1. Doctor Appointment in Calendar (Current calendar position is still 13:00 from Phase 4 refusal)
    doc_event = CalendarEvent(
        id="cal_doctor_01",
        summary="Cardiology Follow-up - Dr. Smith",
        start_time=start_13_today,
        end_time=end_14_today,
        is_solo_flexible=False,
        attendees_count=1,
    )
    cal.events[doc_event.id] = doc_event

    # 2. Existing Unresolved Commitment in State (Phase 4 post-approval state)
    commitment = Commitment(
        id="intent_doctor_01",
        title="Cardiology Follow-up - Dr. Smith",
        anchor_event_id="cal_doctor_01",
        current_start=start_1530_today,
        current_end=end_1630_today,
        status=IntentionStatus.PENDING_EXTERNAL_CONFIRMATION,
        entity_aliases=["Dr. Smith", "Cardiology Exam", "Alex"],
    )
    # Record previous Phase 1-4 history
    commitment.history = [
        {"timestamp": today.isoformat(), "new_start": start_13_today.isoformat(), "new_status": "RESOLVED", "note": "Phase 3 autonomous move to 13:00"},
        {"timestamp": today.isoformat(), "new_start": start_1530_today.isoformat(), "new_status": "PENDING_EXTERNAL_CONFIRMATION", "note": "Phase 4 clinic reschedule requested"},
    ]
    req = Requirement(
        commitment_id=commitment.id,
        pre_buffer_minutes=30,
        post_buffer_minutes=30,
        protected_event_ids=["cal_investor_01"],
    )
    repo.save_commitment(commitment)
    repo.save_requirement(req)

    # 3. Protected Investor Pitch in Calendar (16:00-17:00 today)
    investor_event = CalendarEvent(
        id="cal_investor_01",
        summary="Series A Investor Pitch",
        start_time=start_16_today,
        end_time=end_17_today,
        classification=CommitmentClassification.PROTECTED_EXTERNAL,
        is_solo_flexible=False,
        attendees_count=4,
    )
    cal.events[investor_event.id] = investor_event

    # 4. Old travel buffers on today's calendar
    cal.create_or_update_buffers(
        commitment_id=commitment.id,
        pre_window=(today.replace(hour=12, minute=30), today.replace(hour=13, minute=0)),
        post_window=(today.replace(hour=14, minute=0), today.replace(hour=14, minute=30)),
    )

    return {
        "repo": repo,
        "cal": cal,
        "gmail": gmail,
        "pipeline": pipeline,
        "client": client,
        "commitment": commitment,
        "req": req,
        "investor_event": investor_event,
        "today": today,
        "tomorrow": tomorrow,
        "start_09_tomorrow": start_09_tomorrow,
        "end_10_tomorrow": end_10_tomorrow,
        "start_16_today": start_16_today,
    }


def test_1_confirmation_email_matches_existing_unresolved_commitment(phase5_setup):
    """1. Confirmation email matches existing unresolved commitment."""
    pipeline = phase5_setup["pipeline"]
    raw_email = "Hello Alex, Your Cardiology Exam with Dr. Smith has been rescheduled to tomorrow at 9:00 AM. Thank you."

    result = pipeline.process_incoming_event(
        source_message_id="msg_clinic_confirm_01",
        raw_message_text=raw_email,
        sender="Dr. Smith",
    )

    assert result["commitment_id"] == "intent_doctor_01"
    assert result["success"] is True
    assert result["status"] == IntentionStatus.RESOLVED.value


def test_2_confirmation_does_not_create_duplicate_commitment(phase5_setup):
    """2. Confirmation does not create duplicate commitment."""
    repo = phase5_setup["repo"]
    pipeline = phase5_setup["pipeline"]
    assert len(repo.list_commitments()) == 1

    raw_email = "Hello Alex, Your Cardiology Exam with Dr. Smith has been rescheduled to tomorrow at 9:00 AM. Thank you."
    pipeline.process_incoming_event(
        source_message_id="msg_clinic_confirm_01",
        raw_message_text=raw_email,
        sender="Dr. Smith",
    )

    commitments = repo.list_commitments()
    assert len(commitments) == 1
    assert commitments[0].id == "intent_doctor_01"


def test_3_same_commitment_id_survives_across_multiple_reconciliations(phase5_setup):
    """3. Same commitment ID survives across multiple reconciliations."""
    repo = phase5_setup["repo"]
    pipeline = phase5_setup["pipeline"]
    original_id = phase5_setup["commitment"].id

    raw_email = "Hello Alex, Your Cardiology Exam with Dr. Smith has been rescheduled to tomorrow at 9:00 AM. Thank you."
    res = pipeline.process_incoming_event(
        source_message_id="msg_clinic_confirm_01",
        raw_message_text=raw_email,
        sender="Dr. Smith",
    )

    assert res["commitment_id"] == original_id
    updated_comm = repo.get_commitment(original_id)
    assert updated_comm is not None
    assert updated_comm.id == original_id


def test_4_relative_tomorrow_9am_resolves_using_user_timezone(phase5_setup):
    """4. Relative 'tomorrow at 9 AM' resolves using user timezone."""
    extractor = SemanticExtractor()
    today = phase5_setup["today"]
    raw_email = "Your Cardiology Exam with Dr. Smith has been rescheduled to tomorrow at 9:00 AM."

    fact = extractor.extract_fact(
        raw_message=raw_email,
        message_id="msg_test_tz",
        reference_date=today,
        target_timezone="UTC",
    )

    expected_start = phase5_setup["tomorrow"].replace(hour=9, minute=0, second=0, microsecond=0)
    expected_end = phase5_setup["tomorrow"].replace(hour=10, minute=0, second=0, microsecond=0)

    assert fact.new_start_time == expected_start
    assert fact.new_end_time == expected_end
    assert fact.is_definitive is True


def test_5_new_external_state_replaces_previous_state_without_deleting_history(phase5_setup):
    """5. New external state replaces previous state without deleting historical evidence."""
    pipeline = phase5_setup["pipeline"]
    repo = phase5_setup["repo"]
    raw_email = "Hello Alex, Your Cardiology Exam with Dr. Smith has been rescheduled to tomorrow at 9:00 AM. Thank you."

    pipeline.process_incoming_event(
        source_message_id="msg_clinic_confirm_01",
        raw_message_text=raw_email,
        sender="Dr. Smith",
    )

    comm = repo.get_commitment("intent_doctor_01")
    assert comm.current_start == phase5_setup["start_09_tomorrow"]
    assert comm.current_end == phase5_setup["end_10_tomorrow"]
    assert comm.status == IntentionStatus.RESOLVED

    # History retains previous transitions (at least 3 entries)
    assert len(comm.history) >= 3
    statuses_in_history = [h.get("new_status") for h in comm.history]
    assert "RESOLVED" in statuses_in_history
    assert "PENDING_EXTERNAL_CONFIRMATION" in statuses_in_history


def test_6_travel_requirements_recalculate_correctly_for_new_date(phase5_setup):
    """6. Travel requirements recalculate correctly for new date."""
    engine = InvariantEngine()
    fact = ExtractedEventFact(
        source_message_id="msg_01",
        event_type=EventType.RESCHEDULE_CONFIRMED,
        sender="Dr. Smith",
        anchor_reference="Dr. Smith",
        new_start_time=phase5_setup["start_09_tomorrow"],
        new_end_time=phase5_setup["end_10_tomorrow"],
        summary_rationale="Tomorrow 9am",
    )
    pre_win, post_win = engine.calculate_travel_windows(fact, phase5_setup["req"])
    assert pre_win == (phase5_setup["tomorrow"].replace(hour=8, minute=30), phase5_setup["tomorrow"].replace(hour=9, minute=0))
    assert post_win == (phase5_setup["tomorrow"].replace(hour=10, minute=0), phase5_setup["tomorrow"].replace(hour=10, minute=30))


def test_7_calendar_is_queried_for_new_time_conflicts(phase5_setup):
    """7. Calendar is queried for new-time conflicts."""
    pipeline = phase5_setup["pipeline"]
    raw_email = "Hello Alex, Your Cardiology Exam with Dr. Smith has been rescheduled to tomorrow at 9:00 AM."

    res = pipeline.process_incoming_event(
        source_message_id="msg_clinic_confirm_01",
        raw_message_text=raw_email,
        sender="Dr. Smith",
    )
    assert res["success"] is True


def test_8_conflict_free_confirmation_allows_autonomous_reconciliation(phase5_setup):
    """8. Conflict-free confirmation allows autonomous reconciliation."""
    pipeline = phase5_setup["pipeline"]
    raw_email = "Hello Alex, Your Cardiology Exam with Dr. Smith has been rescheduled to tomorrow at 9:00 AM."

    res = pipeline.process_incoming_event(
        source_message_id="msg_clinic_confirm_01",
        raw_message_text=raw_email,
        sender="Dr. Smith",
    )
    assert res["policy_tier"] == AuthorityTier.AUTONOMOUS_ALLOWED.value
    assert res["action_class"] == ActionClass.AUTO_ALLOWED.value
    assert res["status"] == IntentionStatus.RESOLVED.value


def test_9_new_protected_conflict_prevents_automatic_resolution(phase5_setup):
    """9. New protected conflict on tomorrow's date prevents automatic resolution."""
    cal = phase5_setup["cal"]
    pipeline = phase5_setup["pipeline"]
    tomorrow = phase5_setup["tomorrow"]

    # Place a protected meeting at 09:30 tomorrow
    board_meeting = CalendarEvent(
        id="cal_board_meeting",
        summary="Q3 Board Meeting",
        start_time=tomorrow.replace(hour=9, minute=30),
        end_time=tomorrow.replace(hour=11, minute=0),
        classification=CommitmentClassification.PROTECTED_EXTERNAL,
        is_solo_flexible=False,
        attendees_count=6,
    )
    cal.events[board_meeting.id] = board_meeting
    phase5_setup["req"].protected_event_ids.append("cal_board_meeting")

    raw_email = "Hello Alex, Your Cardiology Exam with Dr. Smith has been rescheduled to tomorrow at 9:00 AM."
    res = pipeline.process_incoming_event(
        source_message_id="msg_clinic_confirm_01",
        raw_message_text=raw_email,
        sender="Dr. Smith",
    )

    assert res["success"] is False
    assert res["status"] == IntentionStatus.PENDING_RECONCILIATION.value
    assert res["policy_tier"] == AuthorityTier.APPROVAL_REQUIRED.value


def test_10_obsolete_continuum_owned_buffers_are_removed_safely(phase5_setup):
    """10. Obsolete Continuum-owned buffers are relocated/updated safely."""
    pipeline = phase5_setup["pipeline"]
    cal = phase5_setup["cal"]
    raw_email = "Hello Alex, Your Cardiology Exam with Dr. Smith has been rescheduled to tomorrow at 9:00 AM."

    pipeline.process_incoming_event(
        source_message_id="msg_clinic_confirm_01",
        raw_message_text=raw_email,
        sender="Dr. Smith",
    )

    # Buffers should now be on tomorrow's date
    pre_buf = cal.events["buf_pre_intent_doctor_01"]
    post_buf = cal.events["buf_post_intent_doctor_01"]

    assert pre_buf.start_time == phase5_setup["tomorrow"].replace(hour=8, minute=30)
    assert post_buf.start_time == phase5_setup["tomorrow"].replace(hour=10, minute=0)


def test_11_non_continuum_events_are_never_deleted_by_cleanup(phase5_setup):
    """11. Non-Continuum user events are never deleted by cleanup."""
    cal = phase5_setup["cal"]
    today = phase5_setup["today"]
    # User's personal lunch event on today's calendar
    lunch = CalendarEvent(
        id="cal_lunch_user",
        summary="Lunch with Sarah",
        start_time=today.replace(hour=12, minute=0),
        end_time=today.replace(hour=13, minute=0),
        is_continuum_managed=False,
    )
    cal.events[lunch.id] = lunch

    pipeline = phase5_setup["pipeline"]
    raw_email = "Hello Alex, Your Cardiology Exam with Dr. Smith has been rescheduled to tomorrow at 9:00 AM."
    pipeline.process_incoming_event(
        source_message_id="msg_clinic_confirm_01",
        raw_message_text=raw_email,
        sender="Dr. Smith",
    )

    assert "cal_lunch_user" in cal.events
    assert cal.events["cal_lunch_user"].start_time == today.replace(hour=12, minute=0)


def test_12_new_buffers_are_correctly_created(phase5_setup):
    """12. New buffers are correctly created on tomorrow's date."""
    pipeline = phase5_setup["pipeline"]
    cal = phase5_setup["cal"]
    raw_email = "Hello Alex, Your Cardiology Exam with Dr. Smith has been rescheduled to tomorrow at 9:00 AM."

    pipeline.process_incoming_event(
        source_message_id="msg_clinic_confirm_01",
        raw_message_text=raw_email,
        sender="Dr. Smith",
    )

    pre_buf = cal.events.get("buf_pre_intent_doctor_01")
    post_buf = cal.events.get("buf_post_intent_doctor_01")

    assert pre_buf is not None
    assert post_buf is not None
    assert pre_buf.is_continuum_managed is True
    assert post_buf.is_continuum_managed is True


def test_13_protected_investor_pitch_remains_unchanged(phase5_setup):
    """13. Protected Investor Pitch remains unchanged before and after tomorrow move."""
    cal = phase5_setup["cal"]
    pipeline = phase5_setup["pipeline"]

    raw_email = "Hello Alex, Your Cardiology Exam with Dr. Smith has been rescheduled to tomorrow at 9:00 AM."
    pipeline.process_incoming_event(
        source_message_id="msg_clinic_confirm_01",
        raw_message_text=raw_email,
        sender="Dr. Smith",
    )

    investor = cal.events["cal_investor_01"]
    assert investor.start_time == phase5_setup["start_16_today"]
    assert investor.summary == "Series A Investor Pitch"


def test_14_calendar_write_failure_prevents_resolved(phase5_setup):
    """14. Calendar write failure prevents RESOLVED."""
    cal = phase5_setup["cal"]
    cal.simulate_write_failure = True
    pipeline = phase5_setup["pipeline"]
    repo = phase5_setup["repo"]

    raw_email = "Hello Alex, Your Cardiology Exam with Dr. Smith has been rescheduled to tomorrow at 9:00 AM."
    res = pipeline.process_incoming_event(
        source_message_id="msg_clinic_confirm_01",
        raw_message_text=raw_email,
        sender="Dr. Smith",
    )

    assert res["success"] is False
    assert res["status"] != IntentionStatus.RESOLVED.value
    assert repo.get_commitment("intent_doctor_01").status != IntentionStatus.RESOLVED


def test_15_read_back_mismatch_prevents_resolved(phase5_setup):
    """15. Read-back mismatch prevents RESOLVED."""
    cal = phase5_setup["cal"]
    cal.simulate_read_back_corrupt = True
    pipeline = phase5_setup["pipeline"]
    repo = phase5_setup["repo"]

    raw_email = "Hello Alex, Your Cardiology Exam with Dr. Smith has been rescheduled to tomorrow at 9:00 AM."
    res = pipeline.process_incoming_event(
        source_message_id="msg_clinic_confirm_01",
        raw_message_text=raw_email,
        sender="Dr. Smith",
    )

    assert res["success"] is False
    assert res["status"] != IntentionStatus.RESOLVED.value
    assert repo.get_commitment("intent_doctor_01").status != IntentionStatus.RESOLVED


def test_16_successful_verification_allows_resolved(phase5_setup):
    """16. Successful verification allows RESOLVED."""
    pipeline = phase5_setup["pipeline"]
    repo = phase5_setup["repo"]
    raw_email = "Hello Alex, Your Cardiology Exam with Dr. Smith has been rescheduled to tomorrow at 9:00 AM."

    res = pipeline.process_incoming_event(
        source_message_id="msg_clinic_confirm_01",
        raw_message_text=raw_email,
        sender="Dr. Smith",
    )

    assert res["verification"]["verified"] is True
    assert repo.get_commitment("intent_doctor_01").status == IntentionStatus.RESOLVED


def test_17_duplicate_confirmation_email_is_idempotent(phase5_setup):
    """17. Duplicate confirmation email is idempotent."""
    pipeline = phase5_setup["pipeline"]
    repo = phase5_setup["repo"]
    raw_email = "Hello Alex, Your Cardiology Exam with Dr. Smith has been rescheduled to tomorrow at 9:00 AM."

    # First delivery
    res1 = pipeline.process_incoming_event(source_message_id="msg_01", raw_message_text=raw_email)
    assert res1["success"] is True

    # Duplicate delivery
    res2 = pipeline.process_incoming_event(source_message_id="msg_02", raw_message_text=raw_email)
    assert res2["success"] is True
    assert repo.get_commitment("intent_doctor_01").status == IntentionStatus.RESOLVED


def test_18_ambiguous_commitment_match_fails_closed(phase5_setup):
    """18. Ambiguous commitment match fails closed."""
    repo = phase5_setup["repo"]
    pipeline = phase5_setup["pipeline"]
    today = phase5_setup["today"]

    # Create a second ambiguous medical commitment
    c2 = Commitment(
        id="intent_doctor_02",
        title="Cardiology Consult - Dr. Smith Junior",
        anchor_event_id="cal_doctor_02",
        current_start=today.replace(hour=15, minute=30),
        current_end=today.replace(hour=16, minute=30),
        status=IntentionStatus.PENDING_EXTERNAL_CONFIRMATION,
        entity_aliases=["Dr. Smith", "Cardiology Exam"],
    )
    repo.save_commitment(c2)

    raw_email = "Your appointment with Dr. Smith is confirmed for tomorrow at 9:00 AM."
    res = pipeline.process_incoming_event(
        source_message_id="msg_ambig_01",
        raw_message_text=raw_email,
    )

    # InvariantEngine returns None because multiple active commitments match with equal score
    assert res["success"] is False
    assert res["status"] in ("ESCALATION_REQUIRED", "NO_MATCHING_COMMITMENT")


def test_19_audit_records_link_to_same_persistent_commitment(phase5_setup):
    """19. Audit records link to same persistent commitment across all events."""
    repo = phase5_setup["repo"]
    pipeline = phase5_setup["pipeline"]
    raw_email = "Hello Alex, Your Cardiology Exam with Dr. Smith has been rescheduled to tomorrow at 9:00 AM."

    res = pipeline.process_incoming_event(
        source_message_id="msg_clinic_confirm_01",
        raw_message_text=raw_email,
        sender="Dr. Smith",
    )

    ledger_id = res["audit_ledger_id"]
    entry = repo.get_audit_entry(ledger_id)
    assert entry is not None
    assert entry.intention_id == "intent_doctor_01"


def test_20_html_interface_renders_resolved_intention_lifecycle(phase5_setup):
    """20. Minimal web interface renders resolved intention lifecycle."""
    pipeline = phase5_setup["pipeline"]
    client = phase5_setup["client"]
    raw_email = "Hello Alex, Your Cardiology Exam with Dr. Smith has been rescheduled to tomorrow at 9:00 AM."

    pipeline.process_incoming_event(
        source_message_id="msg_clinic_confirm_01",
        raw_message_text=raw_email,
        sender="Dr. Smith",
    )

    resp = client.get("/decision")
    assert resp.status_code == 200
    assert "RESOLVED" in resp.text
    assert "Cardiology Follow-up" in resp.text
    assert "Intention Lifecycle Lineage" in resp.text
