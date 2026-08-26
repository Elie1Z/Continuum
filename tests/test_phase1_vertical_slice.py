"""Comprehensive Phase 1 test suite validating the 10 mandatory criteria."""

import pytest
from datetime import datetime, timezone

from continuum.models.schemas import (
    Commitment,
    Requirement,
    ExtractedEventFact,
    CalendarEvent,
    ActionPlan,
)
from continuum.models.state import IntentionStatus, AuthorityTier, EventType
from continuum.semantic.extractor import SemanticExtractor
from continuum.engine.invariants import InvariantEngine
from continuum.policy.guard import PolicyGuard
from continuum.actuators.calendar import InMemoryCalendarAdapter
from continuum.actuators.verifier import ClosedLoopVerifier
from continuum.storage.repository import InMemoryStateRepository, compute_event_hash
from continuum.pipeline import ReconciliationPipeline
from continuum.cli import setup_baseline_environment


@pytest.fixture
def ref_date():
    return datetime(2026, 8, 25, 12, 0, 0, tzinfo=timezone.utc)


# Test 1: Valid appointment update extraction
def test_valid_appointment_update_extraction(ref_date):
    extractor = SemanticExtractor()
    msg = "Notice: Dr. Smith's schedule has opened up early. Your Cardiology Exam has been moved from 2:00 PM to 1:00 PM today."
    fact = extractor.extract_fact(msg, message_id="msg_01", reference_date=ref_date)

    assert fact.event_type == EventType.RESCHEDULE_CONFIRMED
    assert fact.anchor_reference == "Dr. Smith"
    assert fact.new_start_time == datetime(2026, 8, 25, 13, 0, 0, tzinfo=timezone.utc)
    assert fact.new_end_time == datetime(2026, 8, 25, 14, 0, 0, tzinfo=timezone.utc)
    assert fact.is_definitive is True


# Test 2: Existing commitment matching
def test_existing_commitment_matching(ref_date):
    engine = InvariantEngine()
    commitment = Commitment(
        id="intent_cardiology",
        title="Cardiology Exam with Dr. Smith",
        anchor_event_id="gcal_1",
        current_start=datetime(2026, 8, 25, 14, 0, 0, tzinfo=timezone.utc),
        current_end=datetime(2026, 8, 25, 15, 0, 0, tzinfo=timezone.utc),
        entity_aliases=["Dr. Smith", "Cardiology"],
    )
    fact = ExtractedEventFact(
        source_message_id="msg_01",
        event_type=EventType.RESCHEDULE_CONFIRMED,
        sender="Clinic",
        anchor_reference="Dr. Smith",
        new_start_time=datetime(2026, 8, 25, 13, 0, 0, tzinfo=timezone.utc),
        new_end_time=datetime(2026, 8, 25, 14, 0, 0, tzinfo=timezone.utc),
        is_definitive=True,
        summary_rationale="Test match",
    )

    matched = engine.match_commitment(fact, [commitment])
    assert matched is not None
    assert matched.id == "intent_cardiology"


# Test 3: Travel requirement recalculation
def test_travel_requirement_recalculation(ref_date):
    engine = InvariantEngine()
    req = Requirement(commitment_id="intent_1", pre_buffer_minutes=30, post_buffer_minutes=30)
    fact = ExtractedEventFact(
        source_message_id="msg_01",
        event_type=EventType.RESCHEDULE_CONFIRMED,
        sender="Clinic",
        anchor_reference="Dr. Smith",
        new_start_time=datetime(2026, 8, 25, 13, 0, 0, tzinfo=timezone.utc),
        new_end_time=datetime(2026, 8, 25, 14, 0, 0, tzinfo=timezone.utc),
        is_definitive=True,
        summary_rationale="Test travel recalculation",
    )

    pre_win, post_win = engine.calculate_travel_windows(fact, req)
    assert pre_win == (
        datetime(2026, 8, 25, 12, 30, 0, tzinfo=timezone.utc),
        datetime(2026, 8, 25, 13, 0, 0, tzinfo=timezone.utc),
    )
    assert post_win == (
        datetime(2026, 8, 25, 14, 0, 0, tzinfo=timezone.utc),
        datetime(2026, 8, 25, 14, 30, 0, tzinfo=timezone.utc),
    )


# Test 4: Flexible solo event -> autonomous permission
def test_flexible_solo_event_autonomous_permission(ref_date):
    guard = PolicyGuard()
    commitment = Commitment(
        id="intent_1",
        title="Cardiology Exam",
        anchor_event_id="gcal_1",
        current_start=datetime(2026, 8, 25, 14, 0, 0, tzinfo=timezone.utc),
        current_end=datetime(2026, 8, 25, 15, 0, 0, tzinfo=timezone.utc),
    )
    plan = ActionPlan(
        commitment_id="intent_1",
        calendar_event_id="gcal_1",
        new_start=datetime(2026, 8, 25, 13, 0, 0, tzinfo=timezone.utc),
        new_end=datetime(2026, 8, 25, 14, 0, 0, tzinfo=timezone.utc),
        pre_buffer_window=(datetime(2026, 8, 25, 12, 30, tzinfo=timezone.utc), datetime(2026, 8, 25, 13, 0, tzinfo=timezone.utc)),
        post_buffer_window=(datetime(2026, 8, 25, 14, 0, tzinfo=timezone.utc), datetime(2026, 8, 25, 14, 30, tzinfo=timezone.utc)),
        affected_solo_event_ids=["gcal_focus_work"],
        affects_protected_commitment=False,
        requires_external_email=False,
    )
    fact = ExtractedEventFact(
        source_message_id="msg_01",
        event_type=EventType.RESCHEDULE_CONFIRMED,
        sender="Clinic",
        anchor_reference="Dr. Smith",
        new_start_time=datetime(2026, 8, 25, 13, 0, 0, tzinfo=timezone.utc),
        new_end_time=datetime(2026, 8, 25, 14, 0, 0, tzinfo=timezone.utc),
        is_definitive=True,
        summary_rationale="Safe reschedule",
    )

    decision = guard.evaluate_policy(plan, commitment, fact)
    assert decision.tier == AuthorityTier.AUTONOMOUS_ALLOWED


# Test 5: Protected external event -> policy denies autonomous modification
def test_protected_event_denies_autonomous_permission(ref_date):
    guard = PolicyGuard()
    commitment = Commitment(
        id="intent_1",
        title="Cardiology Exam",
        anchor_event_id="gcal_1",
        current_start=datetime(2026, 8, 25, 14, 0, 0, tzinfo=timezone.utc),
        current_end=datetime(2026, 8, 25, 15, 0, 0, tzinfo=timezone.utc),
    )
    plan = ActionPlan(
        commitment_id="intent_1",
        calendar_event_id="gcal_1",
        new_start=datetime(2026, 8, 25, 15, 30, 0, tzinfo=timezone.utc),
        new_end=datetime(2026, 8, 25, 16, 30, 0, tzinfo=timezone.utc),
        pre_buffer_window=(datetime(2026, 8, 25, 15, 0, tzinfo=timezone.utc), datetime(2026, 8, 25, 15, 30, tzinfo=timezone.utc)),
        post_buffer_window=(datetime(2026, 8, 25, 16, 30, tzinfo=timezone.utc), datetime(2026, 8, 25, 17, 0, tzinfo=timezone.utc)),
        affects_protected_commitment=True,  # Collides with Investor Pitch
        requires_external_email=True,
    )
    fact = ExtractedEventFact(
        source_message_id="msg_02",
        event_type=EventType.RESCHEDULE_CONFIRMED,
        sender="Clinic",
        anchor_reference="Dr. Smith",
        new_start_time=datetime(2026, 8, 25, 15, 30, 0, tzinfo=timezone.utc),
        new_end_time=datetime(2026, 8, 25, 16, 30, 0, tzinfo=timezone.utc),
        is_definitive=True,
        summary_rationale="Conflict reschedule",
    )

    decision = guard.evaluate_policy(plan, commitment, fact)
    assert decision.tier == AuthorityTier.APPROVAL_REQUIRED


# Test 6: Duplicate simulated event does not execute twice (Idempotency)
def test_duplicate_event_idempotency(ref_date):
    pipeline, simulator = setup_baseline_environment(ref_date)
    
    # First execution
    res1 = simulator.inject_safe_doctor_reschedule(message_id="msg_dup_1", reference_date=ref_date)
    assert res1["success"] is True
    assert res1["status"] == "RESOLVED"

    # Duplicate execution
    res2 = simulator.inject_safe_doctor_reschedule(message_id="msg_dup_1", reference_date=ref_date)
    assert res2["success"] is False
    assert res2["status"] == "DUPLICATE_IGNORED"


# Test 7: Calendar write failure does NOT mark reconciliation resolved
def test_calendar_write_failure_not_resolved(ref_date):
    pipeline, simulator = setup_baseline_environment(ref_date)
    pipeline.calendar_adapter.simulate_write_failure = True

    res = simulator.inject_safe_doctor_reschedule(message_id="msg_fail_1", reference_date=ref_date)
    assert res["success"] is False
    assert res["status"] == "PENDING_RECONCILIATION"


# Test 8: Calendar write succeeds but read-back mismatch does NOT mark reconciliation resolved
def test_read_back_mismatch_not_resolved(ref_date):
    pipeline, simulator = setup_baseline_environment(ref_date)
    pipeline.calendar_adapter.simulate_read_back_corrupt = True

    res = simulator.inject_safe_doctor_reschedule(message_id="msg_mismatch_1", reference_date=ref_date)
    assert res["success"] is False
    assert res["status"] == "PENDING_RECONCILIATION"
    assert res["verification"]["verified"] is False


# Test 9: Verified external state marks reconciliation RESOLVED
def test_verified_external_state_marks_resolved(ref_date):
    pipeline, simulator = setup_baseline_environment(ref_date)

    res = simulator.inject_safe_doctor_reschedule(message_id="msg_success_1", reference_date=ref_date)
    assert res["success"] is True
    assert res["status"] == "RESOLVED"
    assert res["verification"]["verified"] is True

    # Check updated commitment in repo
    updated_commitment = pipeline.repository.get_commitment(res["commitment_id"])
    assert updated_commitment.current_start == datetime(2026, 8, 25, 13, 0, 0, tzinfo=timezone.utc)
    assert updated_commitment.status == IntentionStatus.RESOLVED

    # Check audit ledger
    audit_trail = pipeline.repository.get_audit_trail(res["commitment_id"])
    assert len(audit_trail) == 1
    assert audit_trail[0].verification_result["verified"] is True


# Test 10: Non-definitive proposal extraction fails closed (Requires approval)
def test_non_definitive_proposal_fails_closed(ref_date):
    guard = PolicyGuard()
    commitment = Commitment(
        id="intent_1",
        title="Cardiology Exam",
        anchor_event_id="gcal_1",
        current_start=datetime(2026, 8, 25, 14, 0, 0, tzinfo=timezone.utc),
        current_end=datetime(2026, 8, 25, 15, 0, 0, tzinfo=timezone.utc),
    )
    plan = ActionPlan(
        commitment_id="intent_1",
        calendar_event_id="gcal_1",
        new_start=datetime(2026, 8, 25, 13, 0, 0, tzinfo=timezone.utc),
        new_end=datetime(2026, 8, 25, 14, 0, 0, tzinfo=timezone.utc),
        pre_buffer_window=(datetime(2026, 8, 25, 12, 30, tzinfo=timezone.utc), datetime(2026, 8, 25, 13, 0, tzinfo=timezone.utc)),
        post_buffer_window=(datetime(2026, 8, 25, 14, 0, tzinfo=timezone.utc), datetime(2026, 8, 25, 14, 30, tzinfo=timezone.utc)),
    )
    proposal_fact = ExtractedEventFact(
        source_message_id="msg_proposal",
        event_type=EventType.RESCHEDULE_PROPOSED,
        sender="Clinic",
        anchor_reference="Dr. Smith",
        new_start_time=datetime(2026, 8, 25, 13, 0, 0, tzinfo=timezone.utc),
        new_end_time=datetime(2026, 8, 25, 14, 0, 0, tzinfo=timezone.utc),
        is_definitive=False,  # Merely proposing
        summary_rationale="Inquiry about possible time change",
    )

    decision = guard.evaluate_policy(plan, commitment, proposal_fact)
    assert decision.tier == AuthorityTier.APPROVAL_REQUIRED
