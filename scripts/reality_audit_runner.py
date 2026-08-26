"""Reality Audit Execution Script for Continuum Phase 1."""

import sys
import json
from datetime import datetime, timezone

sys.path.insert(0, "src")

from continuum.models.schemas import Commitment, Requirement, CalendarEvent
from continuum.models.state import IntentionStatus
from continuum.semantic.extractor import SemanticExtractor
from continuum.actuators.calendar import InMemoryCalendarAdapter
from continuum.storage.repository import InMemoryStateRepository
from continuum.pipeline import ReconciliationPipeline
from continuum.ingress.simulator import DeterministicEventSimulator


def run_gemini_extraction_audit():
    print("=" * 70)
    print("1. GEMINI & SEMANTIC EXTRACTION AUDIT")
    print("=" * 70)
    
    extractor = SemanticExtractor()
    ref_date = datetime(2026, 8, 25, 12, 0, 0, tzinfo=timezone.utc)
    
    test_messages = [
        "Notice: Dr. Smith's schedule has opened up early. Your Cardiology Exam has been moved from 2:00 PM to 1:00 PM today.",
        "Due to a scheduling adjustment, your appointment with Dr. Smith will now begin at 1 PM instead of 2 PM.",
        "Update from the clinic: today’s 14:00 cardiology visit has been brought forward by one hour."
    ]
    
    for i, msg in enumerate(test_messages, 1):
        print(f"\n--- [Test Message {i}] ---")
        print(f"RAW INPUT: \"{msg}\"")
        fact = extractor.extract_fact(msg, message_id=f"msg_audit_{i}", reference_date=ref_date)
        print("EXTRACTED STRUCTURED FACT:")
        print(json.dumps(fact.model_dump(mode="json"), indent=2))


def run_calendar_and_idempotency_audit():
    print("\n" + "=" * 70)
    print("2. GOOGLE CALENDAR READ-WRITE-READ VERIFICATION & IDEMPOTENCY AUDIT")
    print("=" * 70)

    ref_dt = datetime(2026, 8, 25, 12, 0, 0, tzinfo=timezone.utc)

    # Initial Calendar State
    initial_event = CalendarEvent(
        id="gcal_dr_smith_exam",
        summary="Cardiology Exam with Dr. Smith",
        start_time=datetime(2026, 8, 25, 14, 0, 0, tzinfo=timezone.utc),
        end_time=datetime(2026, 8, 25, 15, 0, 0, tzinfo=timezone.utc),
        is_solo_flexible=False,
        attendees_count=2,
    )
    cal = InMemoryCalendarAdapter([initial_event])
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

    pipeline = ReconciliationPipeline(repository=repo, calendar_adapter=cal)
    simulator = DeterministicEventSimulator(pipeline)

    print("\nA. BEFORE RECONCILIATION:")
    before_event = cal.get_event("gcal_dr_smith_exam")
    print(f"   Calendar Event ID: {before_event.id}")
    print(f"   Calendar Start/End: {before_event.start_time.isoformat()} -> {before_event.end_time.isoformat()}")

    print("\nB. RUNNING RECONCILIATION (First Ingestion)...")
    res1 = simulator.inject_safe_doctor_reschedule(message_id="msg_audit_idemp_1", reference_date=ref_dt)
    print(f"   Result Status: {res1['status']}")
    print(f"   Reconciliation Success: {res1['success']}")

    print("\nC. AFTER RECONCILIATION (Fresh Read-Back):")
    after_event = cal.get_event("gcal_dr_smith_exam")
    print(f"   Calendar Event ID: {after_event.id}")
    print(f"   Calendar Start/End: {after_event.start_time.isoformat()} -> {after_event.end_time.isoformat()}")
    print(f"   Continuum Managed Flag: {after_event.is_continuum_managed}")

    print("\nD. IDEMPOTENCY TEST (Injecting EXACT SAME message again):")
    res2 = simulator.inject_safe_doctor_reschedule(message_id="msg_audit_idemp_1", reference_date=ref_dt)
    print(f"   Duplicate Event Response: {res2['status']}")
    print(f"   Execution Skipped: {not res2['success']}")


def run_failure_injections_audit():
    print("\n" + "=" * 70)
    print("3. FAILURE INJECTION TESTS")
    print("=" * 70)

    ref_dt = datetime(2026, 8, 25, 12, 0, 0, tzinfo=timezone.utc)

    # Test 1: Calendar Write Failure
    print("\nA. SIMULATED CALENDAR WRITE FAILURE:")
    initial_event = CalendarEvent(
        id="gcal_dr_smith_exam",
        summary="Cardiology Exam with Dr. Smith",
        start_time=datetime(2026, 8, 25, 14, 0, 0, tzinfo=timezone.utc),
        end_time=datetime(2026, 8, 25, 15, 0, 0, tzinfo=timezone.utc),
    )
    cal1 = InMemoryCalendarAdapter([initial_event])
    cal1.simulate_write_failure = True
    repo1 = InMemoryStateRepository()
    comm1 = Commitment(
        id="intent_1",
        title="Cardiology Exam with Dr. Smith",
        anchor_event_id="gcal_dr_smith_exam",
        current_start=datetime(2026, 8, 25, 14, 0, 0, tzinfo=timezone.utc),
        current_end=datetime(2026, 8, 25, 15, 0, 0, tzinfo=timezone.utc),
    )
    repo1.save_commitment(comm1)
    p1 = ReconciliationPipeline(repo1, cal1)
    s1 = DeterministicEventSimulator(p1)
    r1 = s1.inject_safe_doctor_reschedule(message_id="msg_fail_write", reference_date=ref_dt)
    print(f"   Status returned: {r1['status']} (Expected: PENDING_RECONCILIATION)")
    print(f"   Success boolean: {r1['success']} (Expected: False)")

    # Test 2: Read-Back Mismatch (Desync)
    print("\nB. SIMULATED READ-BACK DESYNC (Write succeeds, read-back returns corrupted/stale time):")
    cal2 = InMemoryCalendarAdapter([initial_event])
    cal2.simulate_read_back_corrupt = True
    repo2 = InMemoryStateRepository()
    comm2 = Commitment(
        id="intent_2",
        title="Cardiology Exam with Dr. Smith",
        anchor_event_id="gcal_dr_smith_exam",
        current_start=datetime(2026, 8, 25, 14, 0, 0, tzinfo=timezone.utc),
        current_end=datetime(2026, 8, 25, 15, 0, 0, tzinfo=timezone.utc),
    )
    repo2.save_commitment(comm2)
    p2 = ReconciliationPipeline(repo2, cal2)
    s2 = DeterministicEventSimulator(p2)
    r2 = s2.inject_safe_doctor_reschedule(message_id="msg_desync_read", reference_date=ref_dt)
    print(f"   Status returned: {r2['status']} (Expected: PENDING_RECONCILIATION)")
    print(f"   Verification verified: {r2['verification']['verified']} (Expected: False)")
    print(f"   Verification error: {r2['verification']['error_message']}")


def run_persistence_audit():
    print("\n" + "=" * 70)
    print("4. PERSISTENCE AUDIT (IN-MEMORY REPOSITORY DUMP)")
    print("=" * 70)

    ref_dt = datetime(2026, 8, 25, 12, 0, 0, tzinfo=timezone.utc)
    initial_event = CalendarEvent(
        id="gcal_dr_smith_exam",
        summary="Cardiology Exam with Dr. Smith",
        start_time=datetime(2026, 8, 25, 14, 0, 0, tzinfo=timezone.utc),
        end_time=datetime(2026, 8, 25, 15, 0, 0, tzinfo=timezone.utc),
    )
    cal = InMemoryCalendarAdapter([initial_event])
    repo = InMemoryStateRepository()
    comm = Commitment(
        id="intent_cardiology_dr_smith",
        title="Cardiology Exam with Dr. Smith",
        anchor_event_id="gcal_dr_smith_exam",
        current_start=datetime(2026, 8, 25, 14, 0, 0, tzinfo=timezone.utc),
        current_end=datetime(2026, 8, 25, 15, 0, 0, tzinfo=timezone.utc),
        entity_aliases=["Dr. Smith", "Cardiology"],
    )
    repo.save_commitment(comm)
    pipeline = ReconciliationPipeline(repo, cal)
    simulator = DeterministicEventSimulator(pipeline)
    simulator.inject_safe_doctor_reschedule(message_id="msg_persisted_run_1", reference_date=ref_dt)

    print("\nPersisted Commitment Record:")
    print(json.dumps(repo.get_commitment("intent_cardiology_dr_smith").model_dump(mode="json"), indent=2))

    print("\nPersisted Audit Ledger Entry:")
    trail = repo.get_audit_trail("intent_cardiology_dr_smith")
    print(json.dumps(trail[0].model_dump(mode="json"), indent=2))


if __name__ == "__main__":
    run_gemini_extraction_audit()
    run_calendar_and_idempotency_audit()
    run_failure_injections_audit()
    run_persistence_audit()
