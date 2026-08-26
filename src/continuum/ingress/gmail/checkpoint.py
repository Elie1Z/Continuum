"""Gmail mailbox history checkpoint manager."""

import logging
from typing import Any
from continuum.storage.repository import StateRepository

logger = logging.getLogger(__name__)


class GmailHistoryCheckpointManager:
    """Persists and manages mailbox historyId checkpoints to process incremental changes safely."""

    def __init__(self, repository: StateRepository):
        self.repository = repository

    def get_last_history_id(self, email: str) -> str | None:
        """Retrieve the last processed historyId for the given mailbox."""
        cp = self.repository.get_mailbox_checkpoint(email)
        if cp:
            return cp.get("last_history_id")
        return None

    def save_checkpoint(self, email: str, history_id: str, watch_expiration: int | None = None) -> None:
        """Save a new checkpoint with the latest historyId and optional expiration timestamp."""
        self.repository.save_mailbox_checkpoint(
            email=email,
            last_history_id=str(history_id),
            watch_expiration=watch_expiration,
        )

    def advance_checkpoint(self, email: str, new_history_id: str) -> None:
        """Advance the checkpoint safely after processing incremental changes."""
        existing = self.repository.get_mailbox_checkpoint(email)
        expiration = existing.get("watch_expiration") if existing else None
        self.save_checkpoint(email, str(new_history_id), expiration)

    def handle_expired_checkpoint(self, email: str, fallback_history_id: str) -> dict[str, Any]:
        """Handle expired or invalid historyId error safely without speculating on missed changes."""
        logger.warning(
            f"Gmail history checkpoint for '{email}' expired or invalid. "
            f"Failing safe: resynchronizing baseline to historyId '{fallback_history_id}' without autonomous calendar mutations."
        )
        self.advance_checkpoint(email, fallback_history_id)
        return {
            "recovered": True,
            "resynchronized_history_id": fallback_history_id,
            "warning": "History was expired. Baseline reset without retroactive mutations.",
        }
