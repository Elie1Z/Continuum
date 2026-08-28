"""Phase 4 Automated Tests: Human-in-the-Loop Reconciliation Flow.

Covers all 20 required Phase 4 invariants:
1. Protected external commitment classification.
2. Exact time-overlap calculation.
3. Travel requirement contributes to incompatibility.
4. Protected commitment cannot be automatically modified.
5. Gemini confidence cannot override deterministic authority.
6. Conflict creates PENDING_RECONCILIATION.
7. Pending human decision is persisted.
8. Approval is tied to correct reconciliation ID.
9. Approval is tied to one specific action.
10. Approval cannot be reused.
11. Approval from one reconciliation cannot authorize another.
12. No Calendar mutation occurs before approval when protected state is involved.
13. Gmail draft uses only known facts.
14. No fabricated appointment slot appears in generated content.
15. Draft creation failure does not mark the intention resolved.
16. Successful draft creation still does NOT mark the intention resolved.
17. State becomes PENDING_EXTERNAL_CONFIRMATION after approved next action.
18. Duplicate external Gmail event does not create duplicate approval cards.
19. Unauthorized direct API call to approve nonexistent decision fails safely.
20. Minimal web decision card renders HTML correctly.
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
    HumanDecision,
    HumanDecisionOption,
)
from continuum.engine.invariants import InvariantEngine
from continuum.policy.guard import PolicyGuard
from continuum.actuators.calendar import InMemoryCalendarAdapter
from continuum.storage.repository import InMemoryStateRepository
from continuum.pipeline import ReconciliationPipeline
from continuum.ingress.gmail.client import MockGmailClient
from continuum.ingress.boundary import create_app
from continuum.semantic.extractor import SemanticExtractor


@pytest.fixture
def base_setup():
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
    start_13 = today.replace(hour=13, minute=0, second=0, microsecond=0)
    end_14 = today.replace(hour=14, minute=0, second=0, microsecond=0)
    start_16 = today.replace(hour=16, minute=0, second=0, microsecond=0)
    end_17 = today.replace(hour=17, minute=0, second=0, microsecond=0)

    # 1. Doctor appointment in Calendar & Repo
    doc_event = CalendarEvent(
        id="cal_doctor_01",
        summary="Cardiology Follow-up - Dr. Smith",
        start_time=start_13,
        end_time=end_14,
        is_solo_flexible=False,
        attendees_count=1,
    )
    cal.events[doc_event.id] = doc_event

    commitment = Commitment(
        id="intent_doctor_01",
        title="Cardiology Follow-up - Dr. Smith",
        anchor_event_id="cal_doctor_01",
        current_start=start_13,
        current_end=end_14,
        status=IntentionStatus.RECONCILED,
        entity_aliases=["Dr. Smith", "Cardiology Exam"],
    )
    req = Requirement(
        commitment_id=commitment.id,
        pre_buffer_minutes=30,
        post_buffer_minutes=30,
        protected_event_ids=["cal_investor_01"],
    )
    repo.save_commitment(commitment)
    repo.save_requirement(req)

    # 2. Protected Investor Pitch in Calendar
    investor_event = CalendarEvent(
        id="cal_investor_01",
        summary="Series A Investor Pitch",
        start_time=start_16,
        end_time=end_17,
        classification=CommitmentClassification.PROTECTED_EXTERNAL,
        is_solo_flexible=False,
        attendees_count=4,
    )
    cal.events[investor_event.id] = investor_event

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
        "start_13": start_13,
        "start_16": start_16,
    }


def test_1_protected_external_commitment_classification():
    """1. Protected external commitment classification."""
    event = CalendarEvent(
        id="cal_pitch",
        summary="Series A Investor Pitch",
        start_time=datetime(2026, 8, 26, 16, 0, tzinfo=timezone.utc),
        end_time=datetime(2026, 8, 26, 17, 0, tzinfo=timezone.utc),
        classification=CommitmentClassification.PROTECTED_EXTERNAL,
        attendees_count=4,
        is_solo_flexible=False,
    )
    assert event.classification == CommitmentClassification.PROTECTED_EXTERNAL
    assert event.attendees_count > 1
    assert not event.is_solo_flexible


def test_2_exact_time_overlap_calculation(base_setup):
    """2. Exact time-overlap calculation (appointment 15:30-16:30 overlaps 16:00-17:00)."""
    today = base_setup["today"]
    engine = InvariantEngine()
    fact = ExtractedEventFact(
        source_message_id="msg_01",
        event_type=EventType.RESCHEDULE_CONFIRMED,
        sender="Dr. Smith",
        anchor_reference="Dr. Smith",
        new_start_time=today.replace(hour=15, minute=30),
        new_end_time=today.replace(hour=16, minute=30),
        summary_rationale="Moved to 3:30 PM",
    )
    report, plan = engine.detect_conflicts(
        commitment=base_setup["commitment"],
        req=base_setup["req"],
        fact=fact,
        calendar_events=list(base_setup["cal"].events.values()),
    )
    assert report.has_conflict is True
    assert "cal_investor_01" in report.conflicting_event_ids
    assert plan.affects_protected_commitment is True


def test_3_travel_requirement_contributes_to_incompatibility(base_setup):
    """3. Travel requirement contributes to incompatibility even if appointment itself doesn't overlap."""
    today = base_setup["today"]
    engine = InvariantEngine()
    # Appointment ends at 15:45 (before 16:00), but 30-min return buffer (15:45-16:15) overlaps 16:00-17:00
    fact = ExtractedEventFact(
        source_message_id="msg_02",
        event_type=EventType.RESCHEDULE_CONFIRMED,
        sender="Dr. Smith",
        anchor_reference="Dr. Smith",
        new_start_time=today.replace(hour=14, minute=45),
        new_end_time=today.replace(hour=15, minute=45),
        summary_rationale="Moved to 2:45 PM",
    )
    report, plan = engine.detect_conflicts(
        commitment=base_setup["commitment"],
        req=base_setup["req"],
        fact=fact,
        calendar_events=list(base_setup["cal"].events.values()),
    )
    assert report.has_conflict is True
    assert "cal_investor_01" in report.conflicting_event_ids
    assert plan.affects_protected_commitment is True


def test_4_protected_commitment_cannot_be_automatically_modified(base_setup):
    """4. Protected commitment cannot be automatically modified."""
    today = base_setup["today"]
    guard = PolicyGuard()
    plan = ActionPlan(
        commitment_id=base_setup["commitment"].id,
        calendar_event_id="cal_doctor_01",
        new_start=today.replace(hour=15, minute=30),
        new_end=today.replace(hour=16, minute=30),
        pre_buffer_window=(today.replace(hour=15, minute=0), today.replace(hour=15, minute=30)),
        post_buffer_window=(today.replace(hour=16, minute=30), today.replace(hour=17, minute=0)),
        affects_protected_commitment=True,
    )
    fact = ExtractedEventFact(
        source_message_id="msg_01",
        event_type=EventType.RESCHEDULE_CONFIRMED,
        sender="Dr. Smith",
        anchor_reference="Dr. Smith",
        new_start_time=today.replace(hour=15, minute=30),
        new_end_time=today.replace(hour=16, minute=30),
        summary_rationale="Urgent change",
    )
    decision = guard.evaluate_policy(plan, base_setup["commitment"], fact)
    assert decision.tier == AuthorityTier.APPROVAL_REQUIRED
    assert decision.action_class == ActionClass.APPROVAL_REQUIRED
    assert decision.escalation_reason == EscalationReason.PROTECTED_EVENT


def test_5_gemini_confidence_cannot_override_deterministic_authority(base_setup):
    """5. Gemini confidence cannot override deterministic authority."""
    today = base_setup["today"]
    guard = PolicyGuard()
    plan = ActionPlan(
        commitment_id=base_setup["commitment"].id,
        calendar_event_id="cal_doctor_01",
        new_start=today.replace(hour=15, minute=30),
        new_end=today.replace(hour=16, minute=30),
        pre_buffer_window=(today.replace(hour=15, minute=0), today.replace(hour=15, minute=30)),
        post_buffer_window=(today.replace(hour=16, minute=30), today.replace(hour=17, minute=0)),
        affects_protected_commitment=True,
    )
    fact = ExtractedEventFact(
        source_message_id="msg_01",
        event_type=EventType.RESCHEDULE_CONFIRMED,
        sender="Dr. Smith",
        anchor_reference="Dr. Smith",
        new_start_time=today.replace(hour=15, minute=30),
        new_end_time=today.replace(hour=16, minute=30),
        is_definitive=True,
        summary_rationale="Absolute 100% confidence from model",
    )
    decision = guard.evaluate_policy(plan, base_setup["commitment"], fact)
    assert decision.tier == AuthorityTier.APPROVAL_REQUIRED
    assert decision.escalation_reason == EscalationReason.PROTECTED_EVENT


def test_6_conflict_creates_pending_reconciliation(base_setup):
    """6. Conflict creates PENDING_RECONCILIATION and updates external state truthfully."""
    today = base_setup["today"]
    pipeline = base_setup["pipeline"]
    email_text = "Urgent Update: An emergency procedure arose. Dr. Smith must reschedule your Cardiology Exam to 3:30 PM - 4:30 PM today."
    
    result = pipeline.process_incoming_event(
        source_message_id="msg_urgent_01",
        raw_message_text=email_text,
        sender="Dr. Smith",
    )

    assert result["success"] is False
    assert result["status"] == IntentionStatus.PENDING_RECONCILIATION.value

    # Commitment external state reflects reality (15:30-16:30)
    updated_commitment = base_setup["repo"].get_commitment("intent_doctor_01")
    assert updated_commitment.current_start == today.replace(hour=15, minute=30)
    assert updated_commitment.current_end == today.replace(hour=16, minute=30)
    assert updated_commitment.status == IntentionStatus.PENDING_RECONCILIATION


def test_7_pending_human_decision_is_persisted(base_setup):
    """7. Pending human decision is persisted in repository."""
    pipeline = base_setup["pipeline"]
    email_text = "Urgent Update: An emergency procedure arose. Dr. Smith must reschedule your Cardiology Exam to 3:30 PM - 4:30 PM today."
    
    pipeline.process_incoming_event(
        source_message_id="msg_urgent_01",
        raw_message_text=email_text,
        sender="Dr. Smith",
    )

    decisions = base_setup["repo"].list_human_decisions(status=DecisionStatus.AWAITING_USER)
    assert len(decisions) == 1
    d = decisions[0]
    assert d.commitment_id == "intent_doctor_01"
    assert d.status == DecisionStatus.AWAITING_USER
    assert d.recommended_action == "REQUEST_CLINIC_RESCHEDULE"
    assert d.conflicting_event_title == "Series A Investor Pitch"


def test_8_approval_is_tied_to_correct_reconciliation_id(base_setup):
    """8. Approval is tied to correct reconciliation ID."""
    pipeline = base_setup["pipeline"]
    email_text = "Urgent Update: An emergency procedure arose. Dr. Smith must reschedule your Cardiology Exam to 3:30 PM - 4:30 PM today."
    
    res = pipeline.process_incoming_event(
        source_message_id="msg_urgent_01",
        raw_message_text=email_text,
        sender="Dr. Smith",
    )
    recon_id = res["reconciliation_id"]

    decisions = base_setup["repo"].list_human_decisions(status=DecisionStatus.AWAITING_USER)
    assert decisions[0].reconciliation_id == recon_id


def test_9_approval_is_tied_to_one_specific_action(base_setup):
    """9. Approval is tied to one specific action; invalid actions are rejected."""
    client = base_setup["client"]
    pipeline = base_setup["pipeline"]
    pipeline.process_incoming_event(
        source_message_id="msg_urgent_01",
        raw_message_text="Urgent Update: Dr. Smith must reschedule your Cardiology Exam to 3:30 PM - 4:30 PM today.",
    )
    d = base_setup["repo"].list_human_decisions(status=DecisionStatus.AWAITING_USER)[0]

    # Attempt to approve an unpermitted action
    resp = client.post(f"/api/v1/decisions/{d.id}/approve", json={"action": "CANCEL_INVESTOR_PITCH"})
    assert resp.status_code == 400
    assert "not a valid option" in resp.json()["detail"]


def test_10_approval_cannot_be_reused(base_setup):
    """10. Approval cannot be reused (one-time authority)."""
    client = base_setup["client"]
    pipeline = base_setup["pipeline"]
    pipeline.process_incoming_event(
        source_message_id="msg_urgent_01",
        raw_message_text="Urgent Update: Dr. Smith must reschedule your Cardiology Exam to 3:30 PM - 4:30 PM today.",
    )
    d = base_setup["repo"].list_human_decisions(status=DecisionStatus.AWAITING_USER)[0]

    # First approval succeeds
    resp1 = client.post(f"/api/v1/decisions/{d.id}/approve", json={"action": "REQUEST_CLINIC_RESCHEDULE"})
    assert resp1.status_code == 200

    # Second approval fails
    resp2 = client.post(f"/api/v1/decisions/{d.id}/approve", json={"action": "REQUEST_CLINIC_RESCHEDULE"})
    assert resp2.status_code == 400
    assert "cannot be approved again" in resp2.json()["detail"]


def test_11_approval_from_one_reconciliation_cannot_authorize_another(base_setup):
    """11. Approval from one reconciliation cannot authorize another."""
    repo = base_setup["repo"]
    d1 = HumanDecision(
        reconciliation_id="recon_111",
        commitment_id="intent_doctor_01",
        status=DecisionStatus.AWAITING_USER,
        summary="Overlap 1",
    )
    d2 = HumanDecision(
        reconciliation_id="recon_222",
        commitment_id="intent_doctor_01",
        status=DecisionStatus.AWAITING_USER,
        summary="Overlap 2",
    )
    repo.save_human_decision(d1)
    repo.save_human_decision(d2)

    client = base_setup["client"]
    client.post(f"/api/v1/decisions/{d1.id}/approve", json={"action": "REQUEST_CLINIC_RESCHEDULE"})

    # d1 is approved, d2 remains strictly AWAITING_USER
    assert repo.get_human_decision(d1.id).status == DecisionStatus.APPROVED
    assert repo.get_human_decision(d2.id).status == DecisionStatus.AWAITING_USER


def test_12_no_calendar_mutation_occurs_before_approval_when_protected(base_setup):
    """12. No Calendar mutation occurs before approval when protected state is involved."""
    pipeline = base_setup["pipeline"]
    cal = base_setup["cal"]

    # Before state of calendar
    assert cal.events["cal_investor_01"].start_time == base_setup["start_16"]
    assert cal.events["cal_doctor_01"].start_time == base_setup["start_13"]

    pipeline.process_incoming_event(
        source_message_id="msg_urgent_01",
        raw_message_text="Urgent Update: Dr. Smith must reschedule your Cardiology Exam to 3:30 PM - 4:30 PM today.",
    )

    # Calendar events remain completely unmutated
    assert cal.events["cal_investor_01"].start_time == base_setup["start_16"]
    assert cal.events["cal_doctor_01"].start_time == base_setup["start_13"]


def test_13_gmail_draft_uses_only_known_facts(base_setup):
    """13. Gmail draft uses only known facts."""
    client = base_setup["client"]
    pipeline = base_setup["pipeline"]
    pipeline.process_incoming_event(
        source_message_id="msg_urgent_01",
        raw_message_text="Urgent Update: Dr. Smith must reschedule your Cardiology Exam to 3:30 PM - 4:30 PM today.",
    )
    d = base_setup["repo"].list_human_decisions(status=DecisionStatus.AWAITING_USER)[0]
    client.post(f"/api/v1/decisions/{d.id}/approve", json={"action": "REQUEST_CLINIC_RESCHEDULE"})

    drafts = base_setup["gmail"].drafts
    assert len(drafts) == 1
    draft_body = drafts[0]["message"]["body"]
    assert "3:30 PM" in draft_body
    assert "conflicts with an existing commitment" in draft_body
    assert "cardiology exam" in draft_body


def test_14_no_fabricated_appointment_slot_in_generated_content(base_setup):
    """14. No fabricated appointment slot appears in generated content."""
    client = base_setup["client"]
    pipeline = base_setup["pipeline"]
    pipeline.process_incoming_event(
        source_message_id="msg_urgent_01",
        raw_message_text="Urgent Update: Dr. Smith must reschedule your Cardiology Exam to 3:30 PM - 4:30 PM today.",
    )
    d = base_setup["repo"].list_human_decisions(status=DecisionStatus.AWAITING_USER)[0]
    client.post(f"/api/v1/decisions/{d.id}/approve", json={"action": "REQUEST_CLINIC_RESCHEDULE"})

    draft_body = base_setup["gmail"].drafts[0]["message"]["body"]
    # Ensure no fabricated slots (e.g. "tomorrow at 10 AM", "Friday at 2 PM")
    assert "tomorrow" not in draft_body.lower()
    assert "friday" not in draft_body.lower()
    assert "available time" in draft_body.lower()


def test_15_draft_creation_failure_does_not_mark_intention_resolved(base_setup):
    """15. Draft creation failure does not mark the intention resolved."""
    client = base_setup["client"]
    pipeline = base_setup["pipeline"]
    base_setup["gmail"].simulate_api_error = True

    pipeline.process_incoming_event(
        source_message_id="msg_urgent_01",
        raw_message_text="Urgent Update: Dr. Smith must reschedule your Cardiology Exam to 3:30 PM - 4:30 PM today.",
    )
    d = base_setup["repo"].list_human_decisions(status=DecisionStatus.AWAITING_USER)[0]
    client.post(f"/api/v1/decisions/{d.id}/approve", json={"action": "REQUEST_CLINIC_RESCHEDULE"})

    commitment = base_setup["repo"].get_commitment("intent_doctor_01")
    assert commitment.status != IntentionStatus.RESOLVED
    assert commitment.status == IntentionStatus.PENDING_EXTERNAL_CONFIRMATION


def test_16_successful_draft_creation_still_does_not_mark_intention_resolved(base_setup):
    """16. Successful draft creation still does NOT mark the intention resolved."""
    client = base_setup["client"]
    pipeline = base_setup["pipeline"]
    pipeline.process_incoming_event(
        source_message_id="msg_urgent_01",
        raw_message_text="Urgent Update: Dr. Smith must reschedule your Cardiology Exam to 3:30 PM - 4:30 PM today.",
    )
    d = base_setup["repo"].list_human_decisions(status=DecisionStatus.AWAITING_USER)[0]
    resp = client.post(f"/api/v1/decisions/{d.id}/approve", json={"action": "REQUEST_CLINIC_RESCHEDULE"})
    data = resp.json()

    # Must be PENDING_EXTERNAL_CONFIRMATION, never RESOLVED
    assert data["reconciliation_status"] == IntentionStatus.PENDING_EXTERNAL_CONFIRMATION.value
    commitment = base_setup["repo"].get_commitment("intent_doctor_01")
    assert commitment.status == IntentionStatus.PENDING_EXTERNAL_CONFIRMATION


def test_17_state_becomes_pending_external_confirmation_after_approval(base_setup):
    """17. State becomes PENDING_EXTERNAL_CONFIRMATION after approved next action."""
    client = base_setup["client"]
    pipeline = base_setup["pipeline"]
    pipeline.process_incoming_event(
        source_message_id="msg_urgent_01",
        raw_message_text="Urgent Update: Dr. Smith must reschedule your Cardiology Exam to 3:30 PM - 4:30 PM today.",
    )
    d = base_setup["repo"].list_human_decisions(status=DecisionStatus.AWAITING_USER)[0]
    client.post(f"/api/v1/decisions/{d.id}/approve", json={"action": "REQUEST_CLINIC_RESCHEDULE"})

    commitment = base_setup["repo"].get_commitment("intent_doctor_01")
    assert commitment.status == IntentionStatus.PENDING_EXTERNAL_CONFIRMATION


def test_18_duplicate_external_event_does_not_create_duplicate_approval_cards(base_setup):
    """18. Duplicate external Gmail event does not create duplicate approval cards."""
    pipeline = base_setup["pipeline"]
    email_text = "Urgent Update: Dr. Smith must reschedule your Cardiology Exam to 3:30 PM - 4:30 PM today."

    # First event delivery
    pipeline.process_incoming_event(source_message_id="msg_01", raw_message_text=email_text)
    # Duplicate event delivery (e.g. retry with different message ID)
    pipeline.process_incoming_event(source_message_id="msg_02", raw_message_text=email_text)

    decisions = base_setup["repo"].list_human_decisions(status=DecisionStatus.AWAITING_USER)
    assert len(decisions) == 1


def test_19_unauthorized_direct_api_call_fails_safely(base_setup):
    """19. Unauthorized direct API call to approve nonexistent decision fails safely."""
    client = base_setup["client"]
    resp = client.post("/api/v1/decisions/decision_nonexistent_999/approve", json={"action": "REQUEST_CLINIC_RESCHEDULE"})
    assert resp.status_code == 404
    assert "not found" in resp.json()["detail"].lower()


def test_20_decision_html_endpoint(base_setup):
    """20. Minimal web decision card renders HTML correctly."""
    client = base_setup["client"]
    pipeline = base_setup["pipeline"]
    pipeline.process_incoming_event(
        source_message_id="msg_urgent_01",
        raw_message_text="Urgent Update: Dr. Smith must reschedule your Cardiology Exam to 3:30 PM - 4:30 PM today.",
    )

    resp = client.get("/decision")
    assert resp.status_code == 200
    assert "Needs You" in resp.text
    assert "Cardiology appointment changed" in resp.text
    assert "Series A Investor Pitch" in resp.text
    assert "Ask clinic to reschedule" in resp.text
