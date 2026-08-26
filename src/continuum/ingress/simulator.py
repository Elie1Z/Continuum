"""Deterministic Event Simulator injecting synthetic events into the unified ingress boundary."""

from datetime import datetime, timezone
from continuum.pipeline import ReconciliationPipeline
from continuum.ingress.events import NormalizedEvent


class DeterministicEventSimulator:
    """Simulates real-world events as NormalizedEvents at the exact same ingress boundary as Gmail."""

    def __init__(self, pipeline: ReconciliationPipeline):
        self.pipeline = pipeline

    def inject_safe_doctor_reschedule(self, message_id: str = "msg_sim_doctor_01", reference_date: datetime | None = None) -> dict:
        """Inject Event 1: Safe autonomous move from 14:00 to 13:00."""
        text = (
            "Notice: Dr. Smith's schedule has opened up early. "
            "Your Cardiology Exam has been moved from 2:00 PM to 1:00 PM today."
        )
        event = NormalizedEvent(
            source="simulator",
            source_event_id=message_id,
            received_at=datetime.now(timezone.utc),
            sender="Clinic Reception <reception@cardiology-center.org>",
            subject="Cardiology Exam Rescheduled",
            body=text,
        )
        return self.pipeline.process_normalized_event(event, reference_date=reference_date)

    def inject_conflict_doctor_reschedule(self, message_id: str = "msg_sim_doctor_02", reference_date: datetime | None = None) -> dict:
        """Inject Event 2: Conflict move to 15:30 (violating 16:00 investor pitch)."""
        text = (
            "Urgent Notice: An emergency surgery arose. "
            "Dr. Smith must reschedule your Cardiology Exam to 3:30 PM today."
        )
        event = NormalizedEvent(
            source="simulator",
            source_event_id=message_id,
            received_at=datetime.now(timezone.utc),
            sender="Clinic Reception <reception@cardiology-center.org>",
            subject="URGENT: Appointment Reschedule",
            body=text,
        )
        return self.pipeline.process_normalized_event(event, reference_date=reference_date)

    def inject_tomorrow_resolution(self, message_id: str = "msg_sim_doctor_03", reference_date: datetime | None = None) -> dict:
        """Inject Event 3: Confirmation moving to tomorrow at 09:00 AM."""
        text = (
            "Confirmed. We have rescheduled Dr. Smith's exam to tomorrow at 09:00 AM."
        )
        event = NormalizedEvent(
            source="simulator",
            source_event_id=message_id,
            received_at=datetime.now(timezone.utc),
            sender="Clinic Reception <reception@cardiology-center.org>",
            subject="Appointment Confirmed for Tomorrow",
            body=text,
        )
        return self.pipeline.process_normalized_event(event, reference_date=reference_date)
