"""Tests for Phase 2.6: Production Firestore state durability, idempotency, and anti-mock live invariants."""

import os
import pytest
from unittest.mock import MagicMock, patch
from datetime import datetime, timezone

from continuum.config import ContinuumConfig, ConfigurationError
from continuum.server import build_app
from continuum.storage.repository import (
    StateRepository,
    DurableJsonStateRepository,
    FirestoreStateRepository,
    compute_event_hash,
)
from continuum.models.schemas import Commitment, Requirement
from continuum.models.state import IntentionStatus
from continuum.pipeline import ReconciliationPipeline
from continuum.actuators.calendar import InMemoryCalendarAdapter
from continuum.ingress.events import NormalizedEvent


def test_live_mode_refuses_local_ephemeral_json_state(monkeypatch, tmp_path):
    """Ensure that CONTINUUM_MODE=live does NOT use local JSON files, but requires managed Firestore."""
    monkeypatch.setenv("CONTINUUM_MODE", "live")
    token_file = tmp_path / "valid_token.json"
    token_file.write_text("{}", encoding="utf-8")
    cfg = ContinuumConfig(mode="live", token_file=str(token_file))

    # Mock valid credentials to isolate the repository check
    mock_creds = MagicMock()
    mock_creds.valid = True
    mock_creds.scopes = ["https://www.googleapis.com/auth/calendar.events", "https://www.googleapis.com/auth/gmail.readonly"]

    with patch("continuum.credentials.ProductionCredentialLoader.load_credentials", return_value=mock_creds):
        with patch("googleapiclient.discovery.build"):
            # When Firestore client fails to connect, build_app MUST fail fast, NOT fall back to local JSON
            with patch("continuum.server.FirestoreStateRepository", side_effect=RuntimeError("Firestore connection failed")):
                with pytest.raises(ConfigurationError) as exc:
                    build_app(cfg)
                assert "Live mode requires connected Google Cloud Firestore persistence" in str(exc.value)


def test_checkpoint_survives_repository_re_instantiation(tmp_path):
    """Ensure that mailbox checkpoints and watch expirations survive repository re-instantiation."""
    state_file = str(tmp_path / "production_durability_test.json")

    # Instance 1: Save checkpoint
    repo_inst1 = DurableJsonStateRepository(file_path=state_file)
    test_email = "doctor.smith@clinic.com"
    test_hist_id = "78910"
    test_expiration = 1789123456000
    repo_inst1.save_mailbox_checkpoint(test_email, test_hist_id, test_expiration)

    # Instance 2: Cold boot re-instantiation
    repo_inst2 = DurableJsonStateRepository(file_path=state_file)
    cp = repo_inst2.get_mailbox_checkpoint(test_email)

    assert cp is not None
    assert cp["email"] == test_email
    assert cp["last_history_id"] == test_hist_id
    assert cp["watch_expiration"] == test_expiration


def test_duplicate_gmail_processing_remains_idempotent_through_repo_abstraction(tmp_path):
    """Ensure that duplicate Gmail processing is rejected by the production repository abstraction."""
    state_file = str(tmp_path / "idempotency_state.json")
    repo = DurableJsonStateRepository(file_path=state_file)

    event_id = "gmail_msg_001_repeat"
    body_text = "Notice: Dr. Smith's Cardiology Exam moved to 1:00 PM today."
    event_hash = compute_event_hash(event_id, body_text)

    # First check: not processed
    assert repo.is_event_processed(event_hash) is False

    # Mark processed
    repo.mark_event_processed(event_hash)
    assert repo.is_event_processed(event_hash) is True

    # Re-instantiate repository (simulating new Cloud Run container worker)
    repo_restarted = DurableJsonStateRepository(file_path=state_file)
    assert repo_restarted.is_event_processed(event_hash) is True


def test_credential_failures_never_fall_back_to_mocks(monkeypatch, tmp_path):
    """Ensure that any credential loading failure in live mode fails fast with ConfigurationError."""
    monkeypatch.setenv("CONTINUUM_MODE", "live")
    monkeypatch.setenv("GOOGLE_CALENDAR_TOKEN_FILE", str(tmp_path / "missing_token.json"))
    monkeypatch.delenv("GOOGLE_APPLICATION_CREDENTIALS", raising=False)
    monkeypatch.delenv("GOOGLE_OAUTH_TOKEN_JSON", raising=False)
    monkeypatch.delenv("GOOGLE_OAUTH_TOKEN_SECRET_NAME", raising=False)

    cfg = ContinuumConfig(mode="live", token_file=str(tmp_path / "missing_token.json"))

    with pytest.raises(ConfigurationError) as exc:
        build_app(cfg)

    err_msg = str(exc.value)
    assert "CONTINUUM_MODE=live requires valid Google credentials" in err_msg or "Live mode credentials could not be loaded" in err_msg
    assert "Continuum refuses to start in live mode with simulated mocks" in err_msg or "FATAL" in err_msg
