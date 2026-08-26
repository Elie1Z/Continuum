"""Core state enums and status definitions for Continuum."""

from enum import Enum


class IntentionStatus(str, Enum):
    """Lifecycle status of a persistent intention / commitment."""
    RECONCILED = "RECONCILED"  # State A: Current reality satisfies user's intention & requirements
    DRIFT_DETECTED = "DRIFT_DETECTED"  # State B: External change detected, evaluation in progress
    PENDING_RECONCILIATION = "PENDING_RECONCILIATION"  # State C: Conflict detected, awaiting external resolution
    RESOLVED = "RESOLVED"  # Reconciled after multi-turn loop resolution


class AuthorityTier(str, Enum):
    """Deterministic authority permissions."""
    AUTONOMOUS_ALLOWED = "AUTONOMOUS_ACTION_ALLOWED"  # Safe, solo flexible blocks & buffer shifts
    APPROVAL_REQUIRED = "APPROVAL_REQUIRED"  # Multi-attendee conflict, external emails, hard boundary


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
