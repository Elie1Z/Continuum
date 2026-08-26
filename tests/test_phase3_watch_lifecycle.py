"""Phase 3.3 and 3.4 Tests: Gmail watch lifecycle, renewal, and expired history recovery."""

import pytest
from datetime import datetime, timezone, timedelta
from continuum.storage.repository import InMemoryStateRepository
from continuum.ingress.gmail.checkpoint import GmailHistoryCheckpointManager
from continuum.ingress.gmail.client import MockGmailClient


def test_watch_expiration_detection():
    """Ensure is_watch_expiring_soon correctly identifies expiring watches."""
    repo = InMemoryStateRepository()
    mgr = GmailHistoryCheckpointManager(repo)
    email = "zerroeli@gmail.com"

    # 1. No checkpoint -> needs renewal
    assert mgr.is_watch_expiring_soon(email) is True

    # 2. Expiration in 10 hours -> needs renewal (threshold 24h)
    exp_10h = int((datetime.now(timezone.utc) + timedelta(hours=10)).timestamp() * 1000)
    mgr.save_checkpoint(email, history_id="1000", watch_expiration=exp_10h)
    assert mgr.is_watch_expiring_soon(email, threshold_hours=24) is True

    # 3. Expiration in 48 hours -> valid, does not need renewal
    exp_48h = int((datetime.now(timezone.utc) + timedelta(hours=48)).timestamp() * 1000)
    mgr.save_checkpoint(email, history_id="1000", watch_expiration=exp_48h)
    assert mgr.is_watch_expiring_soon(email, threshold_hours=24) is False


def test_watch_renewal_execution():
    """Ensure renew_watch_if_needed calls watch_mailbox and persists updated expiration."""
    repo = InMemoryStateRepository()
    mgr = GmailHistoryCheckpointManager(repo)
    client = MockGmailClient()
    email = "zerroeli@gmail.com"

    # Trigger renewal
    res = mgr.renew_watch_if_needed(
        email=email,
        client=client,
        topic_name="projects/continuum-506708/topics/continuum-gmail-topic",
    )

    assert res["renewed"] is True
    assert res["status"] == "WATCH_RENEWED"
    assert res["history_id"] is not None

    # Verify persisted in repository
    cp = repo.get_mailbox_checkpoint(email)
    assert cp is not None
    assert cp["last_history_id"] == res["history_id"]


def test_expired_history_checkpoint_recovery():
    """Ensure handle_expired_checkpoint resynchronizes baseline historyId safely."""
    repo = InMemoryStateRepository()
    mgr = GmailHistoryCheckpointManager(repo)
    email = "zerroeli@gmail.com"

    # Start with stale historyId
    mgr.save_checkpoint(email, history_id="500")

    # Recover with fresh fallback historyId
    recovery = mgr.handle_expired_checkpoint(email, fallback_history_id="9999")

    assert recovery["recovered"] is True
    assert recovery["resynchronized_history_id"] == "9999"

    # Verify repo updated to new baseline
    assert mgr.get_last_history_id(email) == "9999"
