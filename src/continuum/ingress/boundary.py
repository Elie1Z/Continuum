"""Unified Ingress API boundary for Continuum with Pub/Sub retry semantics, health/readiness, and approvals."""

from fastapi import FastAPI, HTTPException, Request, status
from pydantic import BaseModel
from typing import Any
from datetime import datetime, timezone

from continuum.pipeline import ReconciliationPipeline
from continuum.ingress.gmail.source import GmailEventSource
from continuum.ingress.events import NormalizedEvent
from continuum.models.schemas import PendingApproval
from continuum.config import ContinuumConfig


class IngressEventPayload(BaseModel):
    source_message_id: str
    raw_message_text: str
    sender: str = "Clinic Reception"
    subject: str = ""


class ApprovalDecisionPayload(BaseModel):
    decision: str  # "APPROVED" or "REJECTED"
    reviewer_notes: str = ""


def create_app(
    pipeline: ReconciliationPipeline,
    gmail_event_source: GmailEventSource | None = None,
    config: ContinuumConfig | None = None,
) -> FastAPI:
    """Create FastAPI ingress server wired to the reconciliation pipeline."""
    app = FastAPI(title="Continuum Ingress API", version="0.3.0")

    # Liveness & Diagnostics probe
    @app.get("/health")
    def health_check():
        return {
            "status": "healthy",
            "liveness": "alive",
            "mode": config.mode if config else "test",
            "port": config.port if config else 8080,
            "calendar_id": config.calendar_id if config else "primary",
            "pubsub_topic": config.pubsub_topic if config else "",
            "repository_type": pipeline.repository.__class__.__name__,
            "live_adapters_connected": (config.mode == "live") if config else False,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }

    # Readiness probe
    @app.get("/ready")
    def readiness_check():
        try:
            # Check repository connectivity
            pipeline.repository.list_commitments()
            return {
                "status": "ready",
                "repository": "connected",
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
        except Exception as e:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=f"Repository not ready: {str(e)}",
            )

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
        """Google Cloud Pub/Sub Push Subscription endpoint with HTTP 200/503 retry semantics."""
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

        # Pub/Sub Retry Protocol:
        # If error is retryable (transient network, 429, 503), return HTTP 503 to signal Pub/Sub to retry with backoff.
        # If error is non-retryable (poison message, malformed), dead-letter it and return HTTP 200 to acknowledge.
        if result.get("is_retryable"):
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=result.get("error", "Transient error occurred; retrying via Pub/Sub"),
            )

        return result

    # Human Escalations & Pending Approvals
    @app.get("/api/v1/approvals")
    def list_approvals(status_filter: str | None = None):
        return [a.model_dump() for a in pipeline.repository.list_pending_approvals(status=status_filter)]

    @app.post("/api/v1/approvals/{approval_id}/decide")
    def decide_approval(approval_id: str, payload: ApprovalDecisionPayload):
        appr = pipeline.repository.get_pending_approval(approval_id)
        if not appr:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Approval record not found.")

        new_status = payload.decision.upper()
        if new_status not in ("APPROVED", "REJECTED"):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Decision must be APPROVED or REJECTED.")

        pipeline.repository.update_pending_approval_status(approval_id, new_status)
        return {"approval_id": approval_id, "status": new_status, "notes": payload.reviewer_notes}

    # Maintenance & Watchdog
    @app.post("/api/v1/maintenance/watchdog")
    def run_watchdog():
        """Periodic maintenance: clean expired leases and check watch renewals."""
        cleaned_leases = pipeline.repository.clean_expired_leases()
        return {
            "status": "MAINTENANCE_COMPLETE",
            "expired_leases_cleaned": cleaned_leases,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }

    @app.get("/api/v1/deadletters")
    def list_dead_letters():
        return pipeline.repository.list_dead_letters()

    @app.get("/api/v1/commitments")
    def list_commitments():
        return [c.model_dump() for c in pipeline.repository.list_commitments()]

    @app.get("/api/v1/audit")
    def list_audit(intention_id: str | None = None):
        return [e.model_dump() for e in pipeline.repository.get_audit_trail(intention_id)]

    return app
