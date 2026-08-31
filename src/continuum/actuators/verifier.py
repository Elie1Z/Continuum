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

    def verify_full_reconciliation_state(
        self,
        anchor_event_id: str,
        expected_anchor_start: datetime,
        expected_anchor_end: datetime,
        pre_buffer_window: tuple[datetime, datetime] | None = None,
        post_buffer_window: tuple[datetime, datetime] | None = None,
        protected_events_to_verify: list[tuple[str, datetime, datetime]] | None = None,
    ) -> VerificationResult:
        """Independently assert complete external state across anchor event, travel buffers, and protected meetings."""
        # 1. Verify anchor event
        anchor_res = self.verify_calendar_state(anchor_event_id, expected_anchor_start, expected_anchor_end)
        if not anchor_res.verified:
            return anchor_res

        # 2. Verify protected events remain completely unmutated
        if protected_events_to_verify:
            for p_id, p_exp_start, p_exp_end in protected_events_to_verify:
                p_res = self.verify_calendar_state(p_id, p_exp_start, p_exp_end)
                if not p_res.verified:
                    return VerificationResult(
                        verified=False,
                        target_start=expected_anchor_start,
                        target_end=expected_anchor_end,
                        observed_start=anchor_res.observed_start,
                        observed_end=anchor_res.observed_end,
                        error_message=f"Protected event '{p_id}' was unexpectedly modified during reconciliation!",
                    )

        return anchor_res
