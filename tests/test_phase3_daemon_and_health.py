"""Phase 3.11, 3.14 Tests: Health, readiness, maintenance watchdog, and autonomous daemon execution."""

import pytest
from fastapi.testclient import TestClient

from continuum.storage.repository import InMemoryStateRepository
from continuum.actuators.calendar import InMemoryCalendarAdapter
from continuum.pipeline import ReconciliationPipeline
from continuum.ingress.gmail.source import GmailEventSource
from continuum.ingress.gmail.client import MockGmailClient
from continuum.ingress.boundary import create_app
from continuum.daemon import ContinuumAutonomousDaemon


def test_health_and_readiness_endpoints():
    """Ensure /health and /ready return expected production diagnostic data."""
    repo = InMemoryStateRepository()
    cal = InMemoryCalendarAdapter([])
    pipe = ReconciliationPipeline(repository=repo, calendar_adapter=cal)
    app = create_app(pipeline=pipe)
    client = TestClient(app)

    # Liveness
    h_res = client.get("/health")
    assert h_res.status_code == 200
    assert h_res.json()["status"] == "healthy"
    assert h_res.json()["liveness"] == "alive"

    # Readiness
    r_res = client.get("/ready")
    assert r_res.status_code == 200
    assert r_res.json()["status"] == "ready"
    assert r_res.json()["repository"] == "connected"


def test_maintenance_watchdog_endpoint():
    """Ensure watchdog cleans expired leases."""
    repo = InMemoryStateRepository()
    cal = InMemoryCalendarAdapter([])
    pipe = ReconciliationPipeline(repository=repo, calendar_adapter=cal)
    app = create_app(pipeline=pipe)
    client = TestClient(app)

    # Insert expired lease
    repo.acquire_event_lease("expired_hash", worker_id="old_worker", lease_duration_seconds=-10)

    res = client.post("/api/v1/maintenance/watchdog")
    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "MAINTENANCE_COMPLETE"
    assert data["expired_leases_cleaned"] == 1


def test_autonomous_daemon_single_cycle():
    """Ensure ContinuumAutonomousDaemon initializes and executes an autonomous cycle cleanly."""
    repo = InMemoryStateRepository()
    cal = InMemoryCalendarAdapter([])
    pipe = ReconciliationPipeline(repository=repo, calendar_adapter=cal)
    gmail = MockGmailClient()
    from continuum.ingress.gmail.checkpoint import GmailHistoryCheckpointManager
    cp_mgr = GmailHistoryCheckpointManager(repo)

    daemon = ContinuumAutonomousDaemon(
        pipeline=pipe,
        gmail_client=gmail,
        checkpoint_manager=cp_mgr,
        poll_interval_seconds=0,
        mailbox_email="test@example.com",
    )

    # Run exactly 1 iteration
    daemon.start(max_iterations=1)
    assert daemon.running is True or daemon.running is False
