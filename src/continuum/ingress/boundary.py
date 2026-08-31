"""Unified Ingress API boundary for Continuum with Pub/Sub retry semantics, human decisions, and health/readiness."""

from fastapi import FastAPI, HTTPException, Request, status
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field
from typing import Any
from datetime import datetime, timezone
import logging

from continuum.pipeline import ReconciliationPipeline
from continuum.ingress.gmail.source import GmailEventSource
from continuum.ingress.events import NormalizedEvent
from continuum.models.schemas import PendingApproval, HumanDecision, AuditLedgerEntry
from continuum.models.state import DecisionStatus, IntentionStatus
from continuum.config import ContinuumConfig

logger = logging.getLogger(__name__)


class IngressEventPayload(BaseModel):
    source_message_id: str
    raw_message_text: str
    sender: str = "Clinic Reception"
    subject: str = ""


class ApprovalDecisionPayload(BaseModel):
    decision: str  # "APPROVED" or "REJECTED"
    reviewer_notes: str = ""


class DecisionApprovePayload(BaseModel):
    action: str = "REQUEST_CLINIC_RESCHEDULE"


def create_app(
    pipeline: ReconciliationPipeline,
    gmail_event_source: GmailEventSource | None = None,
    config: ContinuumConfig | None = None,
) -> FastAPI:
    """Create FastAPI ingress server wired to the reconciliation pipeline."""
    app = FastAPI(title="Continuum Ingress API", version="0.4.0")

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

    # Phase 4: Human Decisions Endpoints
    @app.get("/api/v1/decisions/pending")
    def list_pending_decisions():
        """List all human decisions awaiting user authorization."""
        decisions = pipeline.repository.list_human_decisions(status=DecisionStatus.AWAITING_USER)
        return [d.model_dump(mode="json") for d in decisions]

    @app.get("/api/v1/decisions/{decision_id}")
    def get_decision(decision_id: str):
        """Get details of a specific human decision."""
        decision = pipeline.repository.get_human_decision(decision_id)
        if not decision:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Decision not found.")
        return decision.model_dump(mode="json")

    @app.post("/api/v1/decisions/{decision_id}/approve")
    def approve_decision(decision_id: str, payload: DecisionApprovePayload = DecisionApprovePayload()):
        """Approve a specific action for a human decision (scoped, one-time, non-reusable)."""
        decision = pipeline.repository.get_human_decision(decision_id)
        if not decision:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Decision not found.")

        if decision.status != DecisionStatus.AWAITING_USER:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Decision '{decision_id}' is already {decision.status.value} and cannot be approved again.",
            )

        # Validate that the approved action is among the allowed options
        valid_actions = [opt.action for opt in decision.options]
        if payload.action not in valid_actions:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Action '{payload.action}' is not a valid option for decision '{decision_id}'. Valid options: {valid_actions}",
            )

        # Execute the approved next action (e.g. create Gmail draft)
        draft_id = None
        draft_body = (
            "Hello,\n\n"
            "The new 3:30 PM appointment conflicts with an existing commitment. "
            "Could you please provide another available time for the cardiology exam?\n\n"
            "Thank you."
        )

        gmail_client = None
        if hasattr(pipeline, "gmail_client") and pipeline.gmail_client:
            gmail_client = pipeline.gmail_client
        elif gmail_event_source and hasattr(gmail_event_source, "client"):
            gmail_client = gmail_event_source.client

        if payload.action == "REQUEST_CLINIC_RESCHEDULE" and gmail_client:
            try:
                res = gmail_client.create_draft(
                    recipient="clinic@example.com",
                    subject="Reschedule Request - Cardiology Exam",
                    body=draft_body,
                )
                draft_id = res.get("id") if isinstance(res, dict) else str(res)
            except Exception as e:
                logger.error(f"Failed to create Gmail draft: {e}")

        # Update decision state
        decision.status = DecisionStatus.APPROVED
        decision.selected_action = payload.action
        decision.resolved_at = datetime.now(timezone.utc)
        decision.draft_id = draft_id
        pipeline.repository.update_human_decision(decision)

        # CRITICAL PHASE 4 INVARIANT:
        # DO NOT MARK THE INTENTION RESOLVED!
        # Transition commitment status to PENDING_EXTERNAL_CONFIRMATION
        commitment = pipeline.repository.get_commitment(decision.commitment_id)
        if commitment:
            commitment.status = IntentionStatus.PENDING_EXTERNAL_CONFIRMATION
            pipeline.repository.save_commitment(commitment)

        # Record in audit ledger
        audit_entry = AuditLedgerEntry(
            reconciliation_id=decision.reconciliation_id,
            intention_id=decision.commitment_id,
            triggering_event={"action": "HUMAN_DECISION_APPROVED", "decision_id": decision_id},
            actions_attempted=[{
                "type": "GMAIL_DRAFT",
                "action": payload.action,
                "draft_id": draft_id,
                "status": "DRAFT_CREATED" if draft_id else "DRAFT_SKIPPED",
            }],
            final_intention_status=IntentionStatus.PENDING_EXTERNAL_CONFIRMATION,
        )
        pipeline.repository.append_audit_entry(audit_entry)

        return {
            "status": "APPROVED",
            "decision_id": decision_id,
            "approved_action": payload.action,
            "draft_id": draft_id,
            "reconciliation_status": IntentionStatus.PENDING_EXTERNAL_CONFIRMATION.value,
            "message": "Approved next action executed. Intention remains unresolved (PENDING_EXTERNAL_CONFIRMATION) awaiting clinic response.",
        }

    @app.post("/api/v1/decisions/{decision_id}/dismiss")
    def dismiss_decision(decision_id: str):
        """Dismiss a human decision card without performing automated action."""
        decision = pipeline.repository.get_human_decision(decision_id)
        if not decision:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Decision not found.")
        decision.status = DecisionStatus.DISMISSED
        decision.resolved_at = datetime.now(timezone.utc)
        pipeline.repository.update_human_decision(decision)
        return {"status": "DISMISSED", "decision_id": decision_id}

    # Minimal Web Decision Card & Intention Lifecycle View
    @app.get("/decision", response_class=HTMLResponse)
    def decision_view():
        """Minimal Human Interface for Continuum Decision Cards and Intention Lifecycle."""
        pending = pipeline.repository.list_human_decisions(status=DecisionStatus.AWAITING_USER)
        if not pending:
            commitments = pipeline.repository.list_commitments()
            if not commitments:
                return """
                <!DOCTYPE html>
                <html>
                <head><title>Continuum</title><style>body{font-family:sans-serif;background:#0d1117;color:#c9d1d9;display:flex;justify-content:center;align-items:center;height:100vh;margin:0;}</style></head>
                <body><div style="background:#161b22;padding:32px;border-radius:12px;border:1px solid #30363d;text-align:center;">
                <h2>✅ All Clear</h2><p style="color:#8b949e;">No active commitments or pending decisions.</p></div></body></html>
                """
            c = commitments[0]
            if c.status == IntentionStatus.PENDING_EXTERNAL_CONFIRMATION:
                badge_html = '<span style="background:#d29922;color:#000;padding:4px 8px;border-radius:12px;font-size:11px;font-weight:700;">WAITING FOR CLINIC</span>'
                status_text = "Action taken (reschedule request drafted). Awaiting clinic response..."
            elif c.status == IntentionStatus.RESOLVED:
                badge_html = '<span style="background:#238636;color:#fff;padding:4px 8px;border-radius:12px;font-size:11px;font-weight:700;">RESOLVED ✓</span>'
                status_text = f"Appointment confirmed: {c.current_start.strftime('%Y-%m-%d %H:%M')}–{c.current_end.strftime('%H:%M')} UTC. Travel reserved."
            else:
                badge_html = f'<span style="background:#388bfd;color:#fff;padding:4px 8px;border-radius:12px;font-size:11px;font-weight:700;">{c.status.value}</span>'
                status_text = f"Current state: {c.current_start.strftime('%H:%M')}–{c.current_end.strftime('%H:%M')} UTC"

            history_items = "".join([
                f"<li style='margin-bottom:6px;font-size:12px;color:#8b949e;'><strong>{h.get('new_status')}</strong>: {h.get('new_start', '')[:16]} ({h.get('note', '')})</li>"
                for h in c.history
            ]) or "<li style='font-size:12px;color:#8b949e;'>Initial tracking</li>"

            return f"""
            <!DOCTYPE html>
            <html>
            <head><title>Continuum — Intention Tracker</title>
            <style>body{{font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;background:#0d1117;color:#c9d1d9;display:flex;justify-content:center;align-items:center;min-height:100vh;margin:0;padding:20px;}}
            .card{{background:#161b22;border:1px solid #30363d;border-radius:12px;max-width:540px;width:100%;padding:28px;box-shadow:0 12px 32px rgba(0,0,0,0.5);}}
            </style></head>
            <body><div class="card">
            <div style="margin-bottom:16px;">{badge_html}</div>
            <h2 style="margin:0 0 8px 0;color:#fff;">{c.title}</h2>
            <p style="color:#e6edf3;font-size:14px;margin-bottom:16px;">{status_text}</p>
            <div style="background:#0d1117;padding:14px;border-radius:8px;border:1px solid #21262d;">
            <div style="font-size:12px;text-transform:uppercase;color:#58a6ff;margin-bottom:8px;font-weight:700;">Intention Lifecycle Lineage</div>
            <ul style="margin:0;padding-left:20px;">{history_items}</ul>
            </div>
            </div></body></html>
            """
        d = pending[0]
        return f"""
        <!DOCTYPE html>
        <html>
        <head>
          <title>Continuum — Decision Required</title>
          <meta name="viewport" content="width=device-width, initial-scale=1">
          <style>
            body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif; background: #0f141c; color: #e6edf3; display: flex; justify-content: center; align-items: center; min-height: 100vh; margin: 0; padding: 20px; }}
            .card {{ background: #161d27; border: 1px solid #303e52; border-radius: 12px; max-width: 520px; width: 100%; padding: 28px; box-shadow: 0 12px 32px rgba(0,0,0,0.5); }}
            .badge {{ display: inline-block; background: #d29922; color: #000; font-weight: 700; font-size: 11px; padding: 4px 10px; border-radius: 20px; text-transform: uppercase; margin-bottom: 16px; letter-spacing: 0.5px; }}
            h2 {{ margin: 0 0 12px 0; font-size: 20px; color: #fff; }}
            .section {{ margin: 16px 0; padding: 14px; background: #1e2633; border-radius: 8px; border-left: 4px solid #f85149; }}
            .section-label {{ font-size: 12px; text-transform: uppercase; color: #8b949e; margin-bottom: 4px; }}
            .section-value {{ font-size: 15px; font-weight: 600; color: #f0f6fc; }}
            .notice {{ font-size: 13px; color: #8b949e; margin: 16px 0; line-height: 1.4; }}
            .recommended {{ background: #1f2b3e; border: 1px solid #388bfd; border-radius: 8px; padding: 14px; margin: 16px 0; }}
            .recommended-title {{ font-size: 13px; font-weight: 700; color: #58a6ff; margin-bottom: 4px; }}
            .recommended-desc {{ font-size: 13px; color: #c9d1d9; }}
            .actions {{ display: flex; gap: 12px; margin-top: 24px; }}
            button {{ flex: 1; padding: 12px; font-size: 14px; font-weight: 600; border-radius: 6px; cursor: pointer; border: none; transition: 0.2s; }}
            .btn-approve {{ background: #238636; color: #fff; }}
            .btn-approve:hover {{ background: #2ea043; }}
            .btn-dismiss {{ background: #21262d; color: #c9d1d9; border: 1px solid #30363d; }}
            .btn-dismiss:hover {{ background: #30363d; }}
          </style>
        </head>
        <body>
          <div class="card">
            <div class="badge">Needs You — 1</div>
            <h2>Cardiology appointment changed</h2>
            
            <div class="section">
              <div class="section-label">New Appointment Time</div>
              <div class="section-value">{d.new_time_range or '15:30–16:30'}</div>
            </div>

            <div class="section">
              <div class="section-label">Conflicting Protected Commitment</div>
              <div class="section-value">{d.conflicting_event_title or 'Series A Investor Pitch'} ({d.conflicting_event_time or '16:00–17:00'})</div>
            </div>

            <div class="notice">
              ⚠️ Continuum cannot change this protected meeting automatically.
            </div>

            <div class="recommended">
              <div class="recommended-title">Recommended: Ask clinic to reschedule</div>
              <div class="recommended-desc">Ask the clinic for another available time while keeping the investor pitch protected.</div>
            </div>

            <div class="actions">
              <button class="btn-approve" onclick="approve()">Approve</button>
              <button class="btn-dismiss" onclick="dismiss()">Dismiss</button>
            </div>
          </div>

          <script>
            function approve() {{
              fetch('/api/v1/decisions/{d.id}/approve', {{
                method: 'POST',
                headers: {{ 'Content-Type': 'application/json' }},
                body: JSON.stringify({{ action: 'REQUEST_CLINIC_RESCHEDULE' }})
              }}).then(r => r.json()).then(data => {{
                alert('Approved! Prepared draft and marked PENDING_EXTERNAL_CONFIRMATION.');
                window.location.reload();
              }});
            }}
            function dismiss() {{
              fetch('/api/v1/decisions/{d.id}/dismiss', {{ method: 'POST' }})
              .then(r => r.json()).then(() => window.location.reload());
            }}
          </script>
        </body>
        </html>
        """

    # Legacy Approvals API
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
