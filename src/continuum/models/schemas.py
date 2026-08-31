"""Pydantic v2 core schemas and domain types for Continuum."""

from datetime import datetime, timezone
from typing import Any
from pydantic import BaseModel, Field
import uuid

from continuum.models.state import (
    IntentionStatus,
    AuthorityTier,
    ActionClass,
    EscalationReason,
    LeaseStatus,
    EventType,
    ActionType,
    CommitmentClassification,
    DecisionStatus,
)


class Requirement(BaseModel):
    """Travel buffers and protection constraints bound to a commitment."""
    id: str = Field(default_factory=lambda: f"req_{uuid.uuid4().hex[:8]}")
    commitment_id: str
    pre_buffer_minutes: int = 30
    post_buffer_minutes: int = 30
    protected_event_ids: list[str] = Field(default_factory=list)


class Commitment(BaseModel):
    """Persistent human intention / commitment."""
    id: str = Field(default_factory=lambda: f"intent_{uuid.uuid4().hex[:8]}")
    title: str
    commitment_type: str = "MEDICAL_APPOINTMENT"
    anchor_event_id: str
    current_start: datetime
    current_end: datetime
    timezone: str = "UTC"
    status: IntentionStatus = IntentionStatus.RECONCILED
    is_hard_anchor: bool = True
    entity_aliases: list[str] = Field(default_factory=list)
    requirements: Requirement | None = None
    history: list[dict[str, Any]] = Field(default_factory=list)

    def record_transition(
        self,
        new_start: datetime,
        new_end: datetime,
        new_status: IntentionStatus,
        note: str = "",
        recon_id: str | None = None,
    ) -> None:
        """Record an immutable state transition in this commitment's historical lineage."""
        self.history.append({
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "previous_start": self.current_start.isoformat(),
            "previous_end": self.current_end.isoformat(),
            "previous_status": self.status.value,
            "new_start": new_start.isoformat(),
            "new_end": new_end.isoformat(),
            "new_status": new_status.value,
            "note": note,
            "reconciliation_id": recon_id,
        })
        self.current_start = new_start
        self.current_end = new_end
        self.status = new_status


class ExtractedEventFact(BaseModel):
    """Structured fact parsed from unstructured incoming message by Gemini."""
    source_message_id: str
    reconciliation_id: str | None = None
    event_type: EventType
    commitment_type: str = "MEDICAL_APPOINTMENT"
    title: str | None = None
    sender: str
    anchor_reference: str  # e.g., "Dr. Smith", "Cardiology Exam"
    old_start_time: datetime | None = None
    new_start_time: datetime
    new_end_time: datetime
    timezone: str = "UTC"
    is_definitive: bool = True
    summary_rationale: str


class CalendarEvent(BaseModel):
    """Representation of a Google Calendar event."""
    id: str
    summary: str
    start_time: datetime
    end_time: datetime
    timezone: str = "UTC"
    classification: CommitmentClassification = CommitmentClassification.FLEXIBLE_PERSONAL
    is_solo_flexible: bool = False
    attendees_count: int = 1
    is_continuum_managed: bool = False
    metadata: dict[str, str] = Field(default_factory=dict)


class ConflictReport(BaseModel):
    """Result of deterministic requirement and timeline conflict evaluation."""
    has_conflict: bool
    drift_detected: bool
    pre_buffer_window: tuple[datetime, datetime]
    post_buffer_window: tuple[datetime, datetime]
    conflicting_event_ids: list[str] = Field(default_factory=list)
    affected_solo_event_ids: list[str] = Field(default_factory=list)
    reason: str


class ActionPlan(BaseModel):
    """Plan of atomic actions to reconcile the commitment."""
    commitment_id: str
    calendar_event_id: str
    reconciliation_id: str | None = None
    new_start: datetime
    new_end: datetime
    pre_buffer_window: tuple[datetime, datetime]
    post_buffer_window: tuple[datetime, datetime]
    affected_solo_event_ids: list[str] = Field(default_factory=list)
    requires_external_email: bool = False
    affects_protected_commitment: bool = False


class PolicyDecision(BaseModel):
    """Deterministic authority decision for an ActionPlan."""
    tier: AuthorityTier
    action_class: ActionClass = ActionClass.AUTO_ALLOWED
    escalation_reason: EscalationReason | None = None
    reason: str


class VerificationResult(BaseModel):
    """Result of closed-loop read-back verification against external API."""
    verified: bool
    target_start: datetime
    target_end: datetime
    observed_start: datetime | None = None
    observed_end: datetime | None = None
    error_message: str | None = None


class HumanDecisionOption(BaseModel):
    """An actionable choice presented to the user for a pending decision."""
    action: str = "REQUEST_CLINIC_RESCHEDULE"
    label: str = "Ask clinic to reschedule"
    description: str = "Ask the clinic for another available time while keeping the investor pitch protected."


class HumanDecision(BaseModel):
    """Persistent decision card requiring human authority when autonomous mutation is denied."""
    id: str = Field(default_factory=lambda: f"decision_{uuid.uuid4().hex[:8]}")
    reconciliation_id: str
    commitment_id: str
    status: DecisionStatus = DecisionStatus.AWAITING_USER
    reason: str = "PROTECTED_COMMITMENT_CONFLICT"
    summary: str
    new_time_range: str = ""
    conflicting_event_title: str = ""
    conflicting_event_time: str = ""
    recommended_action: str = "REQUEST_CLINIC_RESCHEDULE"
    options: list[HumanDecisionOption] = Field(default_factory=lambda: [HumanDecisionOption()])
    selected_action: str | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    resolved_at: datetime | None = None
    draft_id: str | None = None


class PendingApproval(BaseModel):
    """Legacy approval record maintained for backwards compatibility."""
    id: str = Field(default_factory=lambda: f"appr_{uuid.uuid4().hex[:8]}")
    reconciliation_id: str
    commitment_id: str
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    reason: str
    escalation_type: EscalationReason
    proposed_start: datetime
    proposed_end: datetime
    status: str = "PENDING"  # PENDING, APPROVED, REJECTED


class EventLease(BaseModel):
    """Distributed coordination lease for multi-worker deduplication."""
    event_hash: str
    worker_id: str
    acquired_at: datetime
    expires_at: datetime
    status: LeaseStatus = LeaseStatus.CLAIMED


class AuditLedgerEntry(BaseModel):
    """Immutable audit record persisted in storage."""
    ledger_id: str = Field(default_factory=lambda: f"ledg_{uuid.uuid4().hex[:8]}")
    reconciliation_id: str | None = None
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    intention_id: str
    triggering_event: dict[str, Any]
    extracted_fact: dict[str, Any] | None = None
    policy_decision: dict[str, Any] | None = None
    actions_attempted: list[dict[str, Any]] = Field(default_factory=list)
    external_write_results: list[dict[str, Any]] = Field(default_factory=list)
    verification_result: dict[str, Any] | None = None
    final_intention_status: IntentionStatus
