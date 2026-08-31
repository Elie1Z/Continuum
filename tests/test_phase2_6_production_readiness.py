"""Phase 2.6 tests: Production credential loading, scope validation, durable state persistence, and telemetry."""

import os
import json
import pytest
from datetime import datetime, timezone
from continuum.credentials import (
    ProductionCredentialLoader,
    CredentialLoadError,
    CALENDAR_EVENTS_SCOPE,
    CALENDAR_FULL_SCOPE,
    GMAIL_READONLY_SCOPE,
)
from continuum.storage.repository import DurableJsonStateRepository
from continuum.models.schemas import Commitment, Requirement, AuditLedgerEntry
from continuum.models.state import IntentionStatus
from continuum.telemetry import StructuredTelemetry, log_pubsub_received
from continuum.server import build_app
from continuum.config import ContinuumConfig


def test_credential_loader_raises_when_all_sources_missing(monkeypatch, tmp_path):
    """Ensure ProductionCredentialLoader fails cleanly when no credentials exist."""
    monkeypatch.delenv("GOOGLE_OAUTH_TOKEN_SECRET_NAME", raising=False)
    monkeypatch.delenv("GOOGLE_OAUTH_TOKEN_JSON", raising=False)
    monkeypatch.delenv("GOOGLE_APPLICATION_CREDENTIALS", raising=False)

    loader = ProductionCredentialLoader(token_file=str(tmp_path / "non_existent.json"))
    with pytest.raises(CredentialLoadError) as exc:
        loader.load_credentials()
    assert "No valid Google credentials found" in str(exc.value)


def test_credential_loader_parses_env_json(monkeypatch):
    """Ensure ProductionCredentialLoader can parse GOOGLE_OAUTH_TOKEN_JSON."""
    dummy_token = {
        "token": "mock_bearer_token_string",
        "refresh_token": "mock_refresh_token_string",
        "token_uri": "https://oauth2.googleapis.com/token",
        "client_id": "mock_client_id.apps.googleusercontent.com",
        "client_secret": "mock_val",
        "scopes": [GMAIL_READONLY_SCOPE, CALENDAR_EVENTS_SCOPE],
    }
    monkeypatch.setenv("GOOGLE_OAUTH_TOKEN_JSON", json.dumps(dummy_token))
    loader = ProductionCredentialLoader()
    creds = loader._load_from_env_string(json.dumps(dummy_token))
    assert creds is not None
    assert creds.refresh_token == "mock_refresh_token_string"


def test_scope_validation_enforces_calendar_write():
    """Ensure verify_scopes accepts calendar write scopes and rejects read-only scopes."""
    class DummyCreds:
        def __init__(self, scopes):
            self.scopes = scopes

    # Write-capable scopes should pass
    ProductionCredentialLoader.verify_scopes(DummyCreds([GMAIL_READONLY_SCOPE, CALENDAR_EVENTS_SCOPE]))
    ProductionCredentialLoader.verify_scopes(DummyCreds([GMAIL_READONLY_SCOPE, CALENDAR_FULL_SCOPE]))

    # Read-only calendar scope should fail
    with pytest.raises(CredentialLoadError) as exc:
        ProductionCredentialLoader.verify_scopes(DummyCreds([GMAIL_READONLY_SCOPE, "https://www.googleapis.com/auth/calendar.readonly"]))
    assert "lack required calendar write scope" in str(exc.value)


def test_durable_json_state_repository_persists_across_instances(tmp_path):
    """Ensure DurableJsonStateRepository atomically saves and reloads state across process restarts."""
    state_file = str(tmp_path / "test_continuum_state.json")

    # Instance 1: Save data
    repo1 = DurableJsonStateRepository(file_path=state_file)
    comm = Commitment(
        id="intent_persisted_test",
        title="Test Persistent Cardiology",
        anchor_event_id="gcal_12345",
        current_start=datetime(2026, 8, 26, 14, 0, tzinfo=timezone.utc),
        current_end=datetime(2026, 8, 26, 15, 0, tzinfo=timezone.utc),
        status=IntentionStatus.RECONCILED,
    )
    repo1.save_commitment(comm)
    repo1.save_mailbox_checkpoint("doctor@clinic.com", "98765", watch_expiration=1789000000)
    repo1.mark_event_processed("hash_event_123")

    # Instance 2: Boot new instance pointing to same file
    repo2 = DurableJsonStateRepository(file_path=state_file)
    loaded_comm = repo2.get_commitment("intent_persisted_test")
    assert loaded_comm is not None
    assert loaded_comm.title == "Test Persistent Cardiology"

    checkpoint = repo2.get_mailbox_checkpoint("doctor@clinic.com")
    assert checkpoint is not None
    assert checkpoint["last_history_id"] == "98765"
    assert checkpoint["watch_expiration"] == 1789000000

    assert repo2.is_event_processed("hash_event_123") is True
    assert repo2.is_event_processed("non_existent_hash") is False


def test_server_health_route_diagnostics():
    """Ensure the /health route provides transparent status without leaking secrets."""
    cfg = ContinuumConfig(mode="test", port=8080)
    app = build_app(cfg)

    # Find the health route handler
    health_route = next(r for r in app.routes if r.path == "/health")
    response = health_route.endpoint()

    assert response["status"] == "healthy"
    assert response["mode"] == "test"
    assert "repository_type" in response
    assert response["live_adapters_connected"] is False
    # Verify no secret fields are returned
    for key in ["token", "secret", "credentials", "password"]:
        assert key not in response


def test_structured_telemetry_json_output(caplog):
    """Ensure telemetry emits valid JSON logs."""
    import logging
    caplog.set_level(logging.INFO, logger="continuum.telemetry")
    log_pubsub_received("ps_msg_999", "user@domain.com", "55555")

    found_log = False
    for record in caplog.records:
        if "PUBSUB_RECEIVED" in record.message:
            parsed = json.loads(record.message)
            assert parsed["telemetry_stage"] == "PUBSUB_RECEIVED"
            assert parsed["correlation_ids"]["pubsub_message_id"] == "ps_msg_999"
            assert parsed["correlation_ids"]["history_id"] == "55555"
            found_log = True
            break
    assert found_log is True
