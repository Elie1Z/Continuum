"""Unified Ingress API boundary for Continuum."""

from fastapi import FastAPI, HTTPException, Request, status
from pydantic import BaseModel
from typing import Any
from continuum.pipeline import ReconciliationPipeline
from continuum.ingress.gmail.source import GmailEventSource
from continuum.ingress.events import NormalizedEvent


class IngressEventPayload(BaseModel):
    source_message_id: str
    raw_message_text: str
    sender: str = "Clinic Reception"
    subject: str = ""


def create_app(
    pipeline: ReconciliationPipeline,
    gmail_event_source: GmailEventSource | None = None,
) -> FastAPI:
    """Create FastAPI ingress server wired to the reconciliation pipeline."""
    app = FastAPI(title="Continuum Ingress API", version="0.2.0")

    @app.post("/api/v1/ingress/event")
    def ingest_event(payload: IngressEventPayload):
        """Unified ingestion endpoint for simulator and manual test events."""
        event = NormalizedEvent(
            source="simulator",
            source_event_id=payload.source_message_id,
            sender=payload.sender,
            subject=payload.subject,
            body=payload.raw_message_text,
        )
        return pipeline.process_normalized_event(event)

    @app.post("/api/v1/ingress/gmail/pubsub")
    async def ingest_gmail_pubsub(request: Request):
        """Google Cloud Pub/Sub Push Subscription endpoint for Gmail notifications."""
        if not gmail_event_source:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="GmailEventSource not configured on this Continuum instance.",
            )

        try:
            payload = await request.json()
        except Exception:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid JSON payload from Pub/Sub.",
            )

        result = gmail_event_source.handle_pubsub_push(payload)
        return result

    @app.get("/api/v1/commitments")
    def list_commitments():
        return [c.model_dump() for c in pipeline.repository.list_commitments()]

    @app.get("/api/v1/audit")
    def list_audit(intention_id: str | None = None):
        return [e.model_dump() for e in pipeline.repository.get_audit_trail(intention_id)]

    return app
