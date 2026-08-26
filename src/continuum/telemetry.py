"""Structured telemetry and observability logging for Continuum causal chains."""

import json
import logging
from datetime import datetime, timezone
from typing import Any

logger = logging.getLogger("continuum.telemetry")


class StructuredTelemetry:
    """Emits JSON-structured event logs with correlation identifiers for cloud observability."""

    @staticmethod
    def _sanitize(val: Any) -> Any:
        if isinstance(val, dict):
            return {k: ("***REDACTED***" if any(s in k.lower() for s in ["key", "secret", "token", "auth", "password"]) else StructuredTelemetry._sanitize(v)) for k, v in val.items()}
        elif isinstance(val, list):
            return [StructuredTelemetry._sanitize(v) for v in val]
        elif isinstance(val, str):
            if val.startswith("AIzaSy") or val.startswith("AQ.") or "Bearer " in val:
                return "***REDACTED***"
            return val
        return val

    @staticmethod
    def emit(
        stage: str,
        correlation_ids: dict[str, Any] | None = None,
        details: dict[str, Any] | None = None,
        level: int = logging.INFO,
    ) -> None:
        payload = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "telemetry_stage": stage,
            "correlation_ids": StructuredTelemetry._sanitize({k: v for k, v in (correlation_ids or {}).items() if v is not None}),
            "details": StructuredTelemetry._sanitize(details or {}),
        }
        log_line = json.dumps(payload)
        logger.log(level, log_line)


def log_gmail_history_poll_detected(email: str, history_id: str, reconciliation_id: str | None = None):
    StructuredTelemetry.emit(
        stage="GMAIL_HISTORY_POLL_DETECTED",
        correlation_ids={
            "reconciliation_id": reconciliation_id,
            "email": email,
            "history_id": history_id,
            "trigger_mode": "continuous_history_polling",
        },
    )


# Convenient helper functions for standard causal chain stages with reconciliation_id tracing
def log_pubsub_received(pubsub_msg_id: str, email: str, history_id: str, reconciliation_id: str | None = None):
    StructuredTelemetry.emit(
        stage="PUBSUB_RECEIVED",
        correlation_ids={
            "reconciliation_id": reconciliation_id,
            "pubsub_message_id": pubsub_msg_id,
            "email": email,
            "history_id": history_id,
            "trigger_mode": "cloud_pubsub_push",
        },
    )


def log_gmail_history_fetched(history_id: str, messages_count: int, reconciliation_id: str | None = None):
    StructuredTelemetry.emit(
        stage="GMAIL_HISTORY_FETCHED",
        correlation_ids={"reconciliation_id": reconciliation_id, "history_id": history_id},
        details={"messages_count": messages_count},
    )


def log_gmail_message_fetched(gmail_msg_id: str, thread_id: str | None, sender: str, reconciliation_id: str | None = None):
    StructuredTelemetry.emit(
        stage="GMAIL_MESSAGE_FETCHED",
        correlation_ids={"reconciliation_id": reconciliation_id, "gmail_message_id": gmail_msg_id, "thread_id": thread_id},
        details={"sender": sender},
    )


def log_event_normalized(event_id: str, source: str, reconciliation_id: str | None = None):
    StructuredTelemetry.emit(
        stage="EVENT_NORMALIZED",
        correlation_ids={"reconciliation_id": reconciliation_id, "source_event_id": event_id},
        details={"source": source},
    )


def log_facts_extracted(event_id: str, event_type: str, new_start: str, new_end: str, definitive: bool, reconciliation_id: str | None = None):
    StructuredTelemetry.emit(
        stage="FACTS_EXTRACTED",
        correlation_ids={"reconciliation_id": reconciliation_id, "source_event_id": event_id},
        details={"event_type": event_type, "new_start": new_start, "new_end": new_end, "is_definitive": definitive},
    )


def log_commitment_matched(event_id: str, commitment_id: str, title: str, reconciliation_id: str | None = None):
    StructuredTelemetry.emit(
        stage="COMMITMENT_MATCHED",
        correlation_ids={"reconciliation_id": reconciliation_id, "source_event_id": event_id, "commitment_id": commitment_id},
        details={"title": title},
    )


def log_state_drift_detected(commitment_id: str, old_start: str, new_start: str, pre_buffer: str, post_buffer: str, reconciliation_id: str | None = None):
    StructuredTelemetry.emit(
        stage="STATE_DRIFT_DETECTED",
        correlation_ids={"reconciliation_id": reconciliation_id, "commitment_id": commitment_id},
        details={"old_start": old_start, "new_start": new_start, "pre_buffer": pre_buffer, "post_buffer": post_buffer},
    )


def log_policy_decision(commitment_id: str, tier: str, reason: str, action_class: str = "AUTO_ALLOWED", reconciliation_id: str | None = None):
    StructuredTelemetry.emit(
        stage="POLICY_DECISION",
        correlation_ids={"reconciliation_id": reconciliation_id, "commitment_id": commitment_id},
        details={"tier": tier, "action_class": action_class, "reason": reason},
    )


def log_calendar_write(commitment_id: str, event_id: str, success: bool, reconciliation_id: str | None = None):
    StructuredTelemetry.emit(
        stage="CALENDAR_WRITE",
        correlation_ids={"reconciliation_id": reconciliation_id, "commitment_id": commitment_id, "calendar_event_id": event_id},
        details={"write_success": success},
    )


def log_calendar_read_back(commitment_id: str, event_id: str, verified: bool, observed_start: str | None, reconciliation_id: str | None = None):
    StructuredTelemetry.emit(
        stage="CALENDAR_READ_BACK",
        correlation_ids={"reconciliation_id": reconciliation_id, "commitment_id": commitment_id, "calendar_event_id": event_id},
        details={"verified": verified, "observed_start": observed_start},
    )


def log_reconciliation_verified(commitment_id: str, ledger_id: str, status: str, reconciliation_id: str | None = None):
    StructuredTelemetry.emit(
        stage="RECONCILIATION_VERIFIED",
        correlation_ids={"reconciliation_id": reconciliation_id, "commitment_id": commitment_id, "audit_ledger_id": ledger_id},
        details={"final_status": status},
    )


def log_escalation_required(commitment_id: str, reason: str, escalation_id: str, reconciliation_id: str | None = None):
    StructuredTelemetry.emit(
        stage="HUMAN_ESCALATION_REQUIRED",
        correlation_ids={"reconciliation_id": reconciliation_id, "commitment_id": commitment_id, "approval_id": escalation_id},
        details={"reason": reason},
        level=logging.WARNING,
    )
