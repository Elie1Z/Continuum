"""Core state enums and status definitions for Continuum."""

from enum import Enum


class IntentionStatus(str, Enum):
    """Lifecycle status of a persistent intention / commitment."""
    RECONCILED = "RECONCILED"  # State A: Current reality satisfies user's intention & requirements
    DRIFT_DETECTED = "DRIFT_DETECTED"  # State B: External change detected, evaluation in progress
    PENDING_RECONCILIATION = "PENDING_RECONCILIATION"  # State C: Conflict detected, awaiting resolution
    ESCALATION_REQUIRED = "ESCALATION_REQUIRED"  # State D: Ambiguous or protected conflict awaiting human approval
    PENDING_EXTERNAL_CONFIRMATION = "PENDING_EXTERNAL_CONFIRMATION"  # State E: User approved action (e.g. email draft), awaiting external clinic response
    RESOLVED = "RESOLVED"  # Reconciled after multi-turn loop resolution


class CommitmentClassification(str, Enum):
    """Classification of calendar commitments determining autonomous authority."""
    FLEXIBLE_PERSONAL = "FLEXIBLE_PERSONAL"  # Solo focus work, Continuum-created travel blocks, private flexible blocks
    PROTECTED_EXTERNAL = "PROTECTED_EXTERNAL"  # Investor pitch, interview, multi-attendee meeting, hard external commitments


class DecisionStatus(str, Enum):
    """Lifecycle status of a human decision awaiting user authorization."""
    AWAITING_USER = "AWAITING_USER"  # Needs human authority
    APPROVED = "APPROVED"  # User authorized the specific action
    REJECTED = "REJECTED"  # User rejected the proposal
    DISMISSED = "DISMISSED"  # User dismissed without action


class AuthorityTier(str, Enum):
    """Deterministic authority permissions."""
    AUTONOMOUS_ALLOWED = "AUTONOMOUS_ACTION_ALLOWED"  # Safe, solo flexible blocks & buffer shifts
    APPROVAL_REQUIRED = "APPROVAL_REQUIRED"  # Multi-attendee conflict, external emails, hard boundary


class ActionClass(str, Enum):
    """Protected action classes defining autonomous authority boundaries."""
    AUTO_ALLOWED = "AUTO_ALLOWED"  # Autonomous mutation permitted
    APPROVAL_REQUIRED = "APPROVAL_REQUIRED"  # Must escalate to human approval
    FORBIDDEN = "FORBIDDEN"  # Strictly prohibited mutation


class EscalationReason(str, Enum):
    """Specific cause for escalating to human decision."""
    NON_DEFINITIVE = "NON_DEFINITIVE"
    MULTI_PARTY_CONFLICT = "MULTI_PARTY_CONFLICT"
    PROTECTED_EVENT = "PROTECTED_EVENT"
    SIGNIFICANT_OVERLAP = "SIGNIFICANT_OVERLAP"
    AMBIGUOUS_EVIDENCE = "AMBIGUOUS_EVIDENCE"
    TIMEZONE_AMBIGUOUS = "TIMEZONE_AMBIGUOUS"
    FORBIDDEN_ACTION = "FORBIDDEN_ACTION"
    LOW_CONFIDENCE = "LOW_CONFIDENCE"


class LeaseStatus(str, Enum):
    """Distributed lock lease state for concurrent workers."""
    CLAIMED = "CLAIMED"
    PROCESSING = "PROCESSING"
    RESOLVED = "RESOLVED"
    FAILED = "FAILED"
    EXPIRED = "EXPIRED"


class EventType(str, Enum):
    """Classification of incoming external event."""
    RESCHEDULE_CONFIRMED = "RESCHEDULE_CONFIRMED"
    RESCHEDULE_PROPOSED = "RESCHEDULE_PROPOSED"
    CANCELLED = "CANCELLED"
    INFO_UPDATE = "INFO_UPDATE"


class ActionType(str, Enum):
    """Types of actions that can be executed by actuators."""
    CALENDAR_UPDATE = "CALENDAR_UPDATE"
    CALENDAR_CREATE = "CALENDAR_CREATE"
    CALENDAR_DELETE = "CALENDAR_DELETE"
    EMAIL_DRAFT = "EMAIL_DRAFT"
    EMAIL_SEND = "EMAIL_SEND"
