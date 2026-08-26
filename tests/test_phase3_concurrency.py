"""Phase 3.5 Tests: Concurrency control, distributed lease acquisition, and race condition prevention."""

import pytest
from datetime import datetime, timezone, timedelta
from continuum.storage.repository import InMemoryStateRepository, EventLease
from continuum.models.state import LeaseStatus, IntentionStatus
from continuum.models.schemas import Commitment, Requirement, CalendarEvent
from continuum.actuators.calendar import InMemoryCalendarAdapter
from continuum.pipeline import ReconciliationPipeline
from continuum.ingress.events import NormalizedEvent


def test_single_worker_acquires_lease():
    """Ensure a worker can successfully acquire an uncontested lease."""
    repo = InMemoryStateRepository()
    event_hash = "hash_abc_123"

    acquired = repo.acquire_event_lease(event_hash=event_hash, worker_id="worker_1", lease_duration_seconds=60)
    assert acquired is True

    lease = repo.get_event_lease(event_hash)
    assert lease is not None
    assert lease.worker_id == "worker_1"
    assert lease.status == LeaseStatus.CLAIMED


def test_concurrent_worker_race_is_rejected():
    """Ensure that when two workers race for the same event, exactly one succeeds."""
    repo = InMemoryStateRepository()
    event_hash = "hash_concurrent_event"

    worker_1_win = repo.acquire_event_lease(event_hash=event_hash, worker_id="worker_1", lease_duration_seconds=60)
    worker_2_win = repo.acquire_event_lease(event_hash=event_hash, worker_id="worker_2", lease_duration_seconds=60)

    assert worker_1_win is True
    assert worker_2_win is False  # Worker 2 must be locked out

    lease = repo.get_event_lease(event_hash)
    assert lease.worker_id == "worker_1"


def test_expired_lease_is_recovered_by_subsequent_worker():
    """Ensure that if a worker crashes and lease expires, a subsequent worker can safely recover the lease."""
    repo = InMemoryStateRepository()
    event_hash = "hash_crash_recovery"

    # Worker 1 acquires lease in the past
    repo.acquire_event_lease(event_hash=event_hash, worker_id="crashed_worker", lease_duration_seconds=-10)

    # Worker 2 attempts acquisition after expiration
    recovered = repo.acquire_event_lease(event_hash=event_hash, worker_id="healthy_worker", lease_duration_seconds=60)
    assert recovered is True

    lease = repo.get_event_lease(event_hash)
    assert lease.worker_id == "healthy_worker"
    assert lease.status == LeaseStatus.CLAIMED


def test_pipeline_concurrency_guard_skips_active_lease():
    """Ensure ReconciliationPipeline safely skips processing if another worker holds the active lease."""
    now = datetime(2026, 8, 26, 14, 0, tzinfo=timezone.utc)
    cal_event = CalendarEvent(
        id="evt_race",
        summary="Cardiology Exam",
        start_time=now,
        end_time=now + timedelta(hours=1),
    )
    cal = InMemoryCalendarAdapter([cal_event])
    repo = InMemoryStateRepository()

    pipe_1 = ReconciliationPipeline(repository=repo, calendar_adapter=cal, worker_id="worker_1")
    pipe_2 = ReconciliationPipeline(repository=repo, calendar_adapter=cal, worker_id="worker_2")

    # Establish commitment
    comm = Commitment(
        id="intent_race",
        title="Cardiology Exam",
        anchor_event_id="evt_race",
        current_start=now,
        current_end=now + timedelta(hours=1),
        status=IntentionStatus.RECONCILED,
    )
    repo.save_commitment(comm)

    # Pre-claim lease by Worker 1
    event = NormalizedEvent(
        source="simulator",
        source_event_id="msg_race_1",
        sender="Clinic",
        subject="Rescheduled",
        body="Dr. Smith moved your appointment to 1:00 PM today.",
    )
    from continuum.storage.repository import compute_event_hash
    ehash = compute_event_hash(event.source_event_id, event.body)
    repo.acquire_event_lease(ehash, worker_id="worker_1", lease_duration_seconds=120)

    # Worker 2 attempts processing
    res = pipe_2.process_normalized_event(event)
    assert res["success"] is False
    assert res["status"] == "CONCURRENT_LEASE_ACTIVE"
    assert "CONCURRENCY GUARD" in "".join(res["causal_trace"])
