"""Closed-loop read-back verifier asserting actual external state matches target state."""

from datetime import datetime
from continuum.actuators.calendar import CalendarAdapter
from continuum.models.schemas import VerificationResult


class ClosedLoopVerifier:
    """Verifies that an external actuator write successfully reflected in reality."""

    def __init__(self, calendar_adapter: CalendarAdapter):
        self.calendar_adapter = calendar_adapter

    def verify_calendar_state(
        self,
        event_id: str,
        expected_start: datetime,
        expected_end: datetime,
    ) -> VerificationResult:
        """Read back event directly from external calendar and assert time equivalence."""
        actual_event = self.calendar_adapter.get_event(event_id)

        if not actual_event:
            return VerificationResult(
                verified=False,
                target_start=expected_start,
                target_end=expected_end,
                observed_start=None,
                observed_end=None,
                error_message=f"Event {event_id} was not found during read-back verification query.",
            )

        # Assert exact timestamp equivalence
        # Normalize timezone offsets for comparison
        match_start = (actual_event.start_time == expected_start)
        match_end = (actual_event.end_time == expected_end)

        if match_start and match_end:
            return VerificationResult(
                verified=True,
                target_start=expected_start,
                target_end=expected_end,
                observed_start=actual_event.start_time,
                observed_end=actual_event.end_time,
            )

        return VerificationResult(
            verified=False,
            target_start=expected_start,
            target_end=expected_end,
            observed_start=actual_event.start_time,
            observed_end=actual_event.end_time,
            error_message=(
                f"External state desync detected! Expected [{expected_start.isoformat()} - {expected_end.isoformat()}], "
                f"but read back [{actual_event.start_time.isoformat()} - {actual_event.end_time.isoformat()}]."
            ),
        )
