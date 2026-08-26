"""Tests for explicit CONTINUUM_MODE enforcement and anti-mock safety."""

import os
import pytest
from continuum.config import ContinuumConfig, ConfigurationError
from continuum.server import build_app


def test_live_mode_refuses_to_start_without_credentials(monkeypatch, tmp_path):
    """Ensure that CONTINUUM_MODE=live strictly fails fast when credentials are missing."""
    monkeypatch.setenv("CONTINUUM_MODE", "live")
    monkeypatch.setenv("GOOGLE_CALENDAR_TOKEN_FILE", str(tmp_path / "non_existent_token.json"))
    monkeypatch.delenv("GOOGLE_APPLICATION_CREDENTIALS", raising=False)

    cfg = ContinuumConfig(
        mode="live",
        token_file=str(tmp_path / "non_existent_token.json"),
        service_account_file=None,
    )

    with pytest.raises(ConfigurationError) as excinfo:
        build_app(cfg)

    assert "CONTINUUM_MODE=live requires valid Google credentials" in str(excinfo.value)


def test_test_mode_runs_hermetically(monkeypatch):
    """Ensure that CONTINUUM_MODE=test runs safely with mock adapters for development."""
    monkeypatch.setenv("CONTINUUM_MODE", "test")
    cfg = ContinuumConfig(mode="test")
    app = build_app(cfg)

    assert app is not None
    # Verify routes exist
    routes = [r.path for r in app.routes]
    assert "/health" in routes
    assert "/api/v1/ingress/event" in routes
    assert "/api/v1/ingress/gmail/pubsub" in routes


def test_missing_live_gmail_service_raises_configuration_error(monkeypatch, tmp_path):
    """Ensure that if token.json is empty or invalid, live mode fails explicitly."""
    # Create empty/invalid token file
    dummy_token = tmp_path / "token.json"
    dummy_token.write_text("{}", encoding="utf-8")

    cfg = ContinuumConfig(
        mode="live",
        token_file=str(dummy_token),
        service_account_file=None,
    )

    with pytest.raises(ConfigurationError) as excinfo:
        build_app(cfg)

    assert "Live mode credentials could not be loaded" in str(excinfo.value) or "No valid Google credentials found" in str(excinfo.value)
