"""Normalized Ingress Event schema shared by all event sources."""

from datetime import datetime, timezone
from typing import Any, Literal
from pydantic import BaseModel, Field
import uuid


class NormalizedEvent(BaseModel):
    """Unified internal event representation entering the Continuum ingestion boundary."""
    source: Literal["gmail", "simulator", "webhook"]
    source_event_id: str
    received_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    sender: str
    subject: str = ""
    body: str
    raw_headers: dict[str, str] = Field(default_factory=dict)
    metadata: dict[str, Any] = Field(default_factory=dict)

    def to_ingestion_payload(self) -> dict[str, Any]:
        """Convert to standard pipeline parameters."""
        return {
            "source_message_id": self.source_event_id,
            "raw_message_text": self.body,
            "sender": self.sender,
            "metadata": {
                "source": self.source,
                "subject": self.subject,
                **self.metadata,
            },
        }
