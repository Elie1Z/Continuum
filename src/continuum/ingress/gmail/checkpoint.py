"""Gmail mailbox history checkpoint manager with automatic watch renewal and safe recovery."""

import logging
from datetime import datetime, timezone, timedelta
from typing import Any
from continuum.storage.repository import StateRepository
from continuum.telemetry import StructuredTelemetry

logger = logging.getLogger(__name__)


class GmailHistoryCheckpointManager:
    """Persists and manages mailbox historyId checkpoints, watch renewals, and recovery safely."""

    def __init__(self, repository: StateRepository):
        self.repository = repository

    def get_last_history_id(self, email: str) -> str | None:
        """Retrieve the last processed historyId for the given mailbox."""
        cp = self.repository.get_mailbox_checkpoint(email)
        if cp:
            return cp.get("last_history_id")
        return None

    def get_checkpoint(self, email: str) -> dict[str, Any] | None:
        """Retrieve full checkpoint record for mailbox."""
        return self.repository.get_mailbox_checkpoint(email)

    def save_checkpoint(
        self,
        email: str,
        history_id: str,
        watch_expiration: int | None = None,
        last_successful_renewal: str | None = None,
    ) -> None:
        """Save a new checkpoint with the latest historyId and optional expiration timestamp."""
        existing = self.repository.get_mailbox_checkpoint(email) or {}
        renewal_timestamp = last_successful_renewal or existing.get("last_successful_renewal") or datetime.now(timezone.utc).isoformat()
        self.repository.save_mailbox_checkpoint(
            email=email,
            last_history_id=str(history_id),
            watch_expiration=watch_expiration,
        )
        # Update extra lifecycle metadata in checkpoint dict if supported
        cp = self.repository.get_mailbox_checkpoint(email)
        if cp and isinstance(cp, dict):
            cp["last_successful_renewal"] = renewal_timestamp

    def advance_checkpoint(self, email: str, new_history_id: str) -> None:
        """Advance the checkpoint safely after processing incremental changes."""
        existing = self.repository.get_mailbox_checkpoint(email)
        expiration = existing.get("watch_expiration") if existing else None
        renewal = existing.get("last_successful_renewal") if existing else None
        self.save_checkpoint(email, str(new_history_id), expiration, renewal)

    def record_notification_processed(self, email: str) -> None:
        """Record that a notification was received and processed."""
        cp = self.repository.get_mailbox_checkpoint(email)
        if cp and isinstance(cp, dict):
            cp["last_notification_processed"] = datetime.now(timezone.utc).isoformat()

    def is_watch_expiring_soon(self, email: str, threshold_hours: int = 24) -> bool:
        """Check if the Gmail users.watch expiration is within the renewal threshold."""
        cp = self.repository.get_mailbox_checkpoint(email)
        if not cp:
            return True
        expiration_ms = cp.get("watch_expiration")
        if not expiration_ms:
            return True

        # Convert millisecond timestamp to datetime
        exp_dt = datetime.fromtimestamp(expiration_ms / 1000.0, tz=timezone.utc)
        threshold_dt = datetime.now(timezone.utc) + timedelta(hours=threshold_hours)
        return exp_dt <= threshold_dt

    def renew_watch_if_needed(
        self,
        email: str,
        client: Any,
        topic_name: str,
        threshold_hours: int = 24,
    ) -> dict[str, Any]:
        """Renew Gmail watch if expiring soon or absent. Idempotent across multiple workers."""
        if not self.is_watch_expiring_soon(email, threshold_hours=threshold_hours):
            cp = self.repository.get_mailbox_checkpoint(email)
            return {
                "renewed": False,
                "status": "WATCH_STILL_VALID",
                "expiration": cp.get("watch_expiration") if cp else None,
            }

        logger.info(f"Renewing Gmail watch for '{email}' on topic '{topic_name}'...")
        try:
            res = client.watch_mailbox(topic_name=topic_name, label_ids=["INBOX"])
            new_history_id = res.get("historyId")
            new_expiration = res.get("expiration")
            now_iso = datetime.now(timezone.utc).isoformat()

            self.save_checkpoint(
                email=email,
                history_id=str(new_history_id),
                watch_expiration=new_expiration,
                last_successful_renewal=now_iso,
            )

            StructuredTelemetry.emit(
                stage="GMAIL_WATCH_RENEWED",
                correlation_ids={"email": email, "history_id": str(new_history_id)},
                details={"expiration": new_expiration},
            )

            return {
                "renewed": True,
                "status": "WATCH_RENEWED",
                "history_id": str(new_history_id),
                "expiration": new_expiration,
            }
        except Exception as e:
            logger.error(f"Failed to renew watch for '{email}': {e}")
            StructuredTelemetry.emit(
                stage="GMAIL_WATCH_RENEWAL_FAILED",
                correlation_ids={"email": email},
                details={"error": str(e)},
                level=logging.ERROR,
            )
            return {
                "renewed": False,
                "status": "RENEWAL_FAILED",
                "error": str(e),
            }

    def handle_expired_checkpoint(self, email: str, fallback_history_id: str) -> dict[str, Any]:
        """Handle expired or invalid historyId error safely without speculating on missed changes."""
        logger.warning(
            f"Gmail history checkpoint for '{email}' expired or invalid. "
            f"Failing safe: resynchronizing baseline to historyId '{fallback_history_id}' without autonomous calendar mutations."
        )

        StructuredTelemetry.emit(
            stage="GMAIL_HISTORY_EXPIRED",
            correlation_ids={"email": email, "expired_history_id": self.get_last_history_id(email) or ""},
            details={"fallback_history_id": fallback_history_id},
            level=logging.WARNING,
        )

        self.advance_checkpoint(email, fallback_history_id)

        StructuredTelemetry.emit(
            stage="GMAIL_BASELINE_RECOVERED",
            correlation_ids={"email": email, "new_baseline_history_id": fallback_history_id},
        )

        return {
            "recovered": True,
            "resynchronized_history_id": fallback_history_id,
            "warning": "History was expired. Baseline reset without retroactive mutations.",
        }
