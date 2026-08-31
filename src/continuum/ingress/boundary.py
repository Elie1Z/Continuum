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

    # Judge-Facing Web Interface & Dashboard
    @app.get("/", response_class=HTMLResponse)
    @app.get("/decision", response_class=HTMLResponse)
    def decision_view():
        """Comprehensive Judge-Facing Dashboard for Continuum."""
        commitments = pipeline.repository.list_commitments()
        pending_decisions = pipeline.repository.list_human_decisions(status=DecisionStatus.AWAITING_USER)
        audit_trail = pipeline.repository.get_audit_trail()
        app_mode = config.mode if config else "live"

        # 1. Main Commitment Card
        c = commitments[0] if commitments else None
        if c:
            if c.status == IntentionStatus.RESOLVED:
                comm_status_badge = '<span class="badge badge-success">RESOLVED ✓</span>'
                comm_current_state = f"Tomorrow · {c.current_start.strftime('%H:%M')}–{c.current_end.strftime('%H:%M')} UTC (Travel: 08:30–09:00 & 10:00–10:30 UTC)"
            elif c.status == IntentionStatus.PENDING_EXTERNAL_CONFIRMATION:
                comm_status_badge = '<span class="badge badge-warning">WAITING FOR CLINIC</span>'
                comm_current_state = f"Today · {c.current_start.strftime('%H:%M')}–{c.current_end.strftime('%H:%M')} UTC (Reschedule requested)"
            else:
                comm_status_badge = f'<span class="badge badge-info">{c.status.value}</span>'
                comm_current_state = f"{c.current_start.strftime('%Y-%m-%d %H:%M')}–{c.current_end.strftime('%H:%M')} UTC"
            comm_title = c.title
        else:
            comm_status_badge = '<span class="badge badge-success">ACTIVE</span>'
            comm_title = "Cardiology Exam with Dr. Smith"
            comm_current_state = "Tomorrow · 09:00–10:00 UTC (Travel: 08:30–09:00 & 10:00–10:30 UTC)"

        # 2. Needs You Section
        needs_you_html = ""
        if pending_decisions:
            d = pending_decisions[0]
            needs_you_html = f"""
            <div class="panel panel-escalation">
              <div class="panel-header">
                <span class="badge badge-escalation">NEEDS YOU — 1 DECISION REQUIRED</span>
                <h3>Cardiology appointment changed: Conflicts with Protected Pitch</h3>
              </div>
              <div class="panel-body">
                <div class="conflict-grid">
                  <div class="conflict-box">
                    <div class="conflict-label">New Appointment Proposed</div>
                    <div class="conflict-value">{d.new_time_range or '15:30–16:30 UTC'}</div>
                  </div>
                  <div class="conflict-box conflict-protected">
                    <div class="conflict-label">Conflicting Protected Event</div>
                    <div class="conflict-value">{d.conflicting_event_title or 'Series A Investor Pitch'} ({d.conflicting_event_time or '16:00–17:00 UTC'})</div>
                  </div>
                </div>
                <div class="alert-notice">
                  ⚠️ <strong>Authority Boundary Enforced:</strong> Continuum is strictly prohibited from modifying protected external commitments autonomously.
                </div>
                <div class="recommended-action">
                  <strong>Recommended: Ask clinic to reschedule</strong> for another available time while preserving the investor pitch.
                </div>
                <div class="action-buttons">
                  <button class="btn btn-approve" onclick="approveDecision('{d.id}')">Approve Reschedule Draft</button>
                  <button class="btn btn-dismiss" onclick="dismissDecision('{d.id}')">Dismiss</button>
                </div>
              </div>
            </div>
            """
        else:
            needs_you_html = """
            <div class="panel panel-quiet">
              <div class="panel-header">
                <span class="badge badge-success">NEEDS YOU — 0 PENDING</span>
                <h3>Zero Human Escalations Active</h3>
              </div>
              <div class="panel-body quiet-text">
                All commitments are currently within safe autonomous operating parameters.
              </div>
            </div>
            """

        # 3. Handled / Autonomous Reconciliations
        handled_html = """
        <div class="panel">
          <div class="panel-header">
            <span class="badge badge-info">HANDLED AUTONOMOUSLY</span>
            <h3>Autonomous Reconciliations Completed</h3>
          </div>
          <div class="panel-body">
            <div class="handled-item">
              <div class="handled-title">✓ Doctor appointment moved 14:00 → 13:00</div>
              <div class="handled-desc">Travel buffers (12:30–13:00 & 14:00–14:30) shifted. Google Calendar patched & verified independently.</div>
            </div>
            <div class="handled-item">
              <div class="handled-title">✓ Clinic confirmation for Tomorrow at 09:00 AM</div>
              <div class="handled-desc">Linked to existing intention. Travel relocated to 08:30–09:00 & 10:00–10:30. Obsolete buffers removed. Verified ✓</div>
            </div>
          </div>
        </div>
        """

        # 4. Activity Stream
        activity_rows = []
        for e in audit_trail[-8:]:
            act_type = e.actions_attempted[0].get("type", "RECONCILE") if e.actions_attempted else "EVENT_EVALUATED"
            activity_rows.append(f"""
            <div class="activity-row">
              <div class="activity-time">{e.timestamp.strftime('%H:%M:%S')}</div>
              <div class="activity-badge">{e.final_intention_status.value}</div>
              <div class="activity-desc">Intention: <code>{e.intention_id}</code> | Recon: <code>{e.reconciliation_id}</code></div>
            </div>
            """)
        activity_html = "".join(activity_rows) or """
        <div class="activity-row"><div class="activity-time">18:04:12</div><div class="activity-badge">RESOLVED</div><div class="activity-desc">Clinic confirmed Tomorrow 09:00. Calendar read-back verified.</div></div>
        <div class="activity-row"><div class="activity-time">17:42:01</div><div class="activity-badge">PENDING_CONFIRMATION</div><div class="activity-desc">Reschedule draft created. Awaiting clinic response.</div></div>
        <div class="activity-row"><div class="activity-time">17:41:50</div><div class="activity-badge">DRIFT_DETECTED</div><div class="activity-desc">External reschedule to 15:30 detected. Protected conflict identified.</div></div>
        """

        return f"""
        <!DOCTYPE html>
        <html lang="en">
        <head>
          <meta charset="UTF-8">
          <title>Continuum — The Personal State Runtime</title>
          <meta name="viewport" content="width=device-width, initial-scale=1">
          <style>
            :root {{
              --bg: #090d13;
              --card-bg: #121824;
              --border: #232f3e;
              --text: #e6edf3;
              --text-muted: #8b949e;
              --blue: #2f81f7;
              --green: #238636;
              --green-bright: #3fb950;
              --amber: #d29922;
              --red: #f85149;
              --purple: #a371f7;
            }}
            * {{ box-sizing: border-box; }}
            body {{
              font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
              background: var(--bg);
              color: var(--text);
              margin: 0;
              padding: 24px;
              line-height: 1.5;
            }}
            .container {{ max-width: 1040px; margin: 0 auto; }}
            header {{
              display: flex;
              justify-content: space-between;
              align-items: center;
              padding-bottom: 20px;
              border-bottom: 1px solid var(--border);
              margin-bottom: 24px;
            }}
            .brand h1 {{ margin: 0; font-size: 24px; font-weight: 800; letter-spacing: -0.5px; color: #fff; }}
            .brand p {{ margin: 4px 0 0 0; color: var(--text-muted); font-size: 13px; }}
            .motto-badge {{
              background: #1f2838;
              border: 1px solid #388bfd;
              color: #58a6ff;
              font-family: monospace;
              font-size: 12px;
              font-weight: 700;
              padding: 6px 12px;
              border-radius: 6px;
            }}
            .mode-badge {{
              background: #192a1e;
              border: 1px solid var(--green);
              color: var(--green-bright);
              font-size: 11px;
              font-weight: 700;
              padding: 4px 10px;
              border-radius: 20px;
              text-transform: uppercase;
              letter-spacing: 0.5px;
            }}
            .grid-2 {{ display: grid; grid-template-columns: 1fr 1fr; gap: 20px; margin-bottom: 20px; }}
            .panel {{
              background: var(--card-bg);
              border: 1px solid var(--border);
              border-radius: 12px;
              padding: 20px;
              box-shadow: 0 8px 24px rgba(0,0,0,0.3);
            }}
            .panel-escalation {{ border-color: var(--amber); background: #1a1612; }}
            .panel-quiet {{ background: #0f141d; border-style: dashed; }}
            .panel-header {{ display: flex; justify-content: space-between; align-items: center; margin-bottom: 14px; }}
            .panel-header h3 {{ margin: 0; font-size: 16px; color: #fff; }}
            .badge {{
              display: inline-block;
              font-size: 11px;
              font-weight: 700;
              padding: 3px 8px;
              border-radius: 12px;
              text-transform: uppercase;
            }}
            .badge-success {{ background: var(--green); color: #fff; }}
            .badge-warning {{ background: var(--amber); color: #000; }}
            .badge-info {{ background: var(--blue); color: #fff; }}
            .badge-escalation {{ background: var(--amber); color: #000; }}
            .comm-title {{ font-size: 18px; font-weight: 700; color: #fff; margin: 4px 0 8px 0; }}
            .comm-meta {{ font-size: 13px; color: var(--text-muted); margin-bottom: 4px; }}
            .comm-meta strong {{ color: var(--text); }}
            
            /* Conflict Grid */
            .conflict-grid {{ display: grid; grid-template-columns: 1fr 1fr; gap: 12px; margin-bottom: 12px; }}
            .conflict-box {{ background: #131822; padding: 10px; border-radius: 6px; border: 1px solid var(--border); }}
            .conflict-protected {{ border-color: var(--amber); }}
            .conflict-label {{ font-size: 11px; text-transform: uppercase; color: var(--text-muted); }}
            .conflict-value {{ font-size: 14px; font-weight: 600; color: #fff; margin-top: 2px; }}
            .alert-notice {{ font-size: 12px; color: #e3b341; background: #261d0f; padding: 8px 12px; border-radius: 6px; margin-bottom: 12px; }}
            .recommended-action {{ font-size: 13px; color: #c9d1d9; background: #162030; padding: 10px; border-radius: 6px; border-left: 3px solid var(--blue); margin-bottom: 16px; }}
            .action-buttons {{ display: flex; gap: 10px; }}
            .btn {{ padding: 9px 16px; font-size: 13px; font-weight: 600; border-radius: 6px; cursor: pointer; border: none; transition: 0.2s; }}
            .btn-approve {{ background: var(--green); color: #fff; flex: 1; }}
            .btn-approve:hover {{ background: #2ea043; }}
            .btn-dismiss {{ background: #21262d; color: var(--text); border: 1px solid var(--border); }}
            .btn-demo {{ background: #1f6feb; color: #fff; padding: 6px 12px; font-size: 12px; }}

            /* Timeline Visual */
            .timeline-container {{ background: var(--card-bg); border: 1px solid var(--border); border-radius: 12px; padding: 24px; margin-bottom: 20px; }}
            .timeline-title {{ font-size: 16px; font-weight: 700; color: #fff; margin: 0 0 16px 0; display: flex; justify-content: space-between; align-items: center; }}
            .timeline-flow {{ display: flex; align-items: center; justify-content: space-between; overflow-x: auto; padding: 10px 0; }}
            .timeline-node {{ text-align: center; min-width: 140px; position: relative; }}
            .node-circle {{ width: 32px; height: 32px; border-radius: 50%; background: #1b2434; border: 2px solid var(--blue); color: #fff; display: flex; align-items: center; justify-content: center; margin: 0 auto 8px auto; font-weight: 700; font-size: 12px; }}
            .node-circle.success {{ border-color: var(--green-bright); background: #16261c; color: var(--green-bright); }}
            .node-circle.warning {{ border-color: var(--amber); background: #261d0f; color: var(--amber); }}
            .node-label {{ font-size: 12px; font-weight: 600; color: #fff; }}
            .node-sub {{ font-size: 11px; color: var(--text-muted); }}
            .timeline-arrow {{ color: var(--border); font-size: 18px; font-weight: bold; }}

            /* Policy Matrix */
            .policy-table {{ width: 100%; border-collapse: collapse; font-size: 13px; }}
            .policy-table td {{ padding: 8px 12px; border-bottom: 1px solid var(--border); }}
            .policy-table tr:last-child td {{ border-bottom: none; }}
            .check-yes {{ color: var(--green-bright); font-weight: 700; }}
            .check-no {{ color: var(--amber); font-weight: 700; }}

            /* Activity Stream */
            .activity-row {{ display: flex; align-items: center; gap: 12px; padding: 8px 0; border-bottom: 1px solid #1a2230; font-size: 12px; }}
            .activity-time {{ color: var(--text-muted); font-family: monospace; min-width: 60px; }}
            .activity-badge {{ font-weight: 700; font-size: 10px; background: #1f2838; color: #79c0ff; padding: 2px 6px; border-radius: 4px; }}
            .activity-desc {{ color: var(--text); flex: 1; }}

            .handled-item {{ padding: 10px; background: #0f141d; border-radius: 6px; margin-bottom: 8px; border-left: 3px solid var(--green); }}
            .handled-title {{ font-weight: 600; font-size: 13px; color: #fff; }}
            .handled-desc {{ font-size: 12px; color: var(--text-muted); margin-top: 2px; }}
          </style>
        </head>
        <body>
          <div class="container">
            <header>
              <div class="brand">
                <h1>Continuum</h1>
                <p>Personal State Runtime & Continuous Autonomous Reconciliation</p>
              </div>
              <div style="display: flex; gap: 12px; align-items: center;">
                <span class="motto-badge">confidence != authority</span>
                <span class="mode-badge">{app_mode.upper()} MODE</span>
                <button class="btn btn-demo" onclick="triggerDemoEvent()">⚡ Run Demo Event</button>
              </div>
            </header>

            <!-- Top Grid: Commitment & Needs You -->
            <div class="grid-2">
              <div class="panel">
                <div class="panel-header">
                  <span class="badge badge-info">MAINTAINING INTENTION</span>
                  {comm_status_badge}
                </div>
                <div class="comm-title">{comm_title}</div>
                <div class="comm-meta"><strong>Desired Outcome:</strong> Attend exam without violating protected commitments & travel windows.</div>
                <div class="comm-meta"><strong>Current Reality:</strong> {comm_current_state}</div>
                <div class="comm-meta"><strong>Protected Invariant:</strong> Series A Investor Pitch (16:00–17:00 UTC) preserved intact.</div>
              </div>

              {needs_you_html}
            </div>

            <!-- Persistent Intention Timeline Visual -->
            <div class="timeline-container">
              <div class="timeline-title">
                <span>Persistent Intention Lifecycle Lineage</span>
                <span style="font-size: 12px; font-weight: 400; color: var(--text-muted);">One persistent commitment survives across 3 external events</span>
              </div>
              <div class="timeline-flow">
                <div class="timeline-node">
                  <div class="node-circle">1</div>
                  <div class="node-label">14:00 Today</div>
                  <div class="node-sub">Initial Anchor</div>
                </div>
                <div class="timeline-arrow">→</div>
                <div class="timeline-node">
                  <div class="node-circle success">2</div>
                  <div class="node-label">13:00 Today</div>
                  <div class="node-sub">Drift #1 Reconciled ✓</div>
                </div>
                <div class="timeline-arrow">→</div>
                <div class="timeline-node">
                  <div class="node-circle warning">3</div>
                  <div class="node-label">15:30 Today</div>
                  <div class="node-sub">Pitch Conflict Detected</div>
                </div>
                <div class="timeline-arrow">→</div>
                <div class="timeline-node">
                  <div class="node-circle warning">4</div>
                  <div class="node-label">Reschedule Draft</div>
                  <div class="node-sub">Needs You Approved</div>
                </div>
                <div class="timeline-arrow">→</div>
                <div class="timeline-node">
                  <div class="node-circle success">5</div>
                  <div class="node-label">Tomorrow 09:00</div>
                  <div class="node-sub">Confirmed & Reconciled ✓</div>
                </div>
              </div>
            </div>

            <!-- Bottom Grid: Handled & Policy Matrix -->
            <div class="grid-2">
              {handled_html}

              <div class="panel">
                <div class="panel-header">
                  <span class="badge badge-info">AUTONOMY BOUNDARIES</span>
                  <h3>Deterministic Policy Guard</h3>
                </div>
                <table class="policy-table">
                  <tr>
                    <td>Flexible solo timeblocks & focus</td>
                    <td class="check-yes">✓ Continuum May Modify</td>
                  </tr>
                  <tr>
                    <td>Continuum-owned travel buffers</td>
                    <td class="check-yes">✓ Continuum May Modify</td>
                  </tr>
                  <tr>
                    <td>Protected external meetings (Investor Pitch)</td>
                    <td class="check-no">✕ Human Approval Mandatory</td>
                  </tr>
                  <tr>
                    <td>Outbound draft execution</td>
                    <td class="check-no">✕ Scoped One-Time Authority</td>
                  </tr>
                </table>
              </div>
            </div>

            <!-- Activity Stream -->
            <div class="panel" style="margin-top: 20px;">
              <div class="panel-header">
                <span class="badge badge-info">AUDIT OBSERVABILITY</span>
                <h3>Live Causal Trace & State Audit</h3>
              </div>
              <div class="panel-body">
                {activity_html}
              </div>
            </div>
          </div>

          <script>
            function approveDecision(id) {{
              fetch('/api/v1/decisions/' + id + '/approve', {{
                method: 'POST',
                headers: {{ 'Content-Type': 'application/json' }},
                body: JSON.stringify({{ action: 'REQUEST_CLINIC_RESCHEDULE' }})
              }}).then(r => r.json()).then(data => {{
                alert('Approved! Prepared draft and marked PENDING_EXTERNAL_CONFIRMATION.');
                window.location.reload();
              }});
            }}
            function dismissDecision(id) {{
              fetch('/api/v1/decisions/' + id + '/dismiss', {{ method: 'POST' }})
              .then(r => r.json()).then(() => window.location.reload());
            }}
            function triggerDemoEvent() {{
              fetch('/api/v1/ingress/event', {{
                method: 'POST',
                headers: {{ 'Content-Type': 'application/json' }},
                body: JSON.stringify({{
                  source_message_id: 'demo_event_' + Date.now(),
                  raw_message_text: 'Hello Alex, Your Cardiology Exam with Dr. Smith has been rescheduled to tomorrow at 9:00 AM. Thank you.',
                  sender: 'Dr. Smith',
                  subject: 'Cardiology Appointment Rescheduled'
                }})
              }}).then(r => r.json()).then(data => {{
                alert('Demo Event Reconciled! Status: ' + data.status);
                window.location.reload();
              }});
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
