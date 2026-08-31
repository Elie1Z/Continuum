"""Deterministic invariant, requirement, and conflict calculation engine."""

from datetime import timedelta
from continuum.models.state import CommitmentClassification
from continuum.models.schemas import (
    Commitment,
    Requirement,
    ExtractedEventFact,
    CalendarEvent,
    ConflictReport,
    ActionPlan,
)


class InvariantEngine:
    """Calculates temporal requirements, drift, and conflicts deterministically."""

    def match_commitment(self, fact: ExtractedEventFact, commitments: list[Commitment]) -> Commitment | None:
        """Find the active commitment corresponding to the extracted fact with fail-closed ambiguity safety."""
        if not commitments:
            return None

        # 1. Direct ID match
        for c in commitments:
            if fact.source_message_id == c.id:
                return c

        ref_lower = (fact.anchor_reference or "").lower().strip()
        ref_words = {w for w in ref_lower.replace('-', ' ').split() if len(w) > 3}
        fact_title_lower = (fact.title or "").lower().strip()

        matches_with_scores: list[tuple[Commitment, int]] = []

        for c in commitments:
            score = 0
            title_lower = c.title.lower().strip()
            title_words = {w for w in title_lower.replace('-', ' ').split() if len(w) > 3}
            alias_words = {w for a in c.entity_aliases for w in a.lower().replace('-', ' ').split() if len(w) > 3}

            # Substring / Exact title match
            if ref_lower and (ref_lower in title_lower or title_lower in ref_lower):
                score += 10
            for alias in c.entity_aliases:
                a_lower = alias.lower().strip()
                if ref_lower and (ref_lower in a_lower or a_lower in ref_lower):
                    score += 8
            if fact_title_lower and (fact_title_lower in title_lower or title_lower in fact_title_lower):
                score += 6
            if ref_words & (title_words | alias_words):
                score += 4 * len(ref_words & (title_words | alias_words))

            # Prioritize unresolved multi-event lifecycle commitments awaiting confirmation
            if score > 0:
                if c.status in (
                    "PENDING_EXTERNAL_CONFIRMATION",
                    "PENDING_RECONCILIATION",
                    "ESCALATION_REQUIRED",
                    "DRIFT_DETECTED",
                ):
                    score += 5
                matches_with_scores.append((c, score))

        if not matches_with_scores:
            return None

        # Sort by score descending
        matches_with_scores.sort(key=lambda x: x[1], reverse=True)
        top_score = matches_with_scores[0][1]
        top_matches = [c for c, s in matches_with_scores if s == top_score]

        # Fail-closed invariant: Ambiguous matching with multiple distinct top candidates must NOT guess
        if len(top_matches) > 1:
            return None

        return top_matches[0]

    def calculate_travel_windows(self, fact: ExtractedEventFact, req: Requirement) -> tuple[tuple, tuple]:
        """Calculate pre-travel and post-travel required time windows."""
        pre_start = fact.new_start_time - timedelta(minutes=req.pre_buffer_minutes)
        pre_end = fact.new_start_time
        post_start = fact.new_end_time
        post_end = fact.new_end_time + timedelta(minutes=req.post_buffer_minutes)
        return (pre_start, pre_end), (post_start, post_end)

    def detect_conflicts(
        self,
        commitment: Commitment,
        req: Requirement,
        fact: ExtractedEventFact,
        calendar_events: list[CalendarEvent],
    ) -> tuple[ConflictReport, ActionPlan]:
        """Evaluate timeline requirements, detect collisions and build an ActionPlan."""
        drift_detected = (
            commitment.current_start != fact.new_start_time or
            commitment.current_end != fact.new_end_time
        )

        pre_window, post_window = self.calculate_travel_windows(fact, req)
        total_window_start = pre_window[0]
        total_window_end = post_window[1]

        conflicting_ids: list[str] = []
        affected_solo_ids: list[str] = []

        for event in calendar_events:
            # Ignore the anchor event itself
            if event.id == commitment.anchor_event_id:
                continue

            # Check if event overlaps with the required [total_window_start, total_window_end]
            overlap_start = max(event.start_time, total_window_start)
            overlap_end = min(event.end_time, total_window_end)

            if overlap_start < overlap_end:
                # Collision detected
                is_protected = (
                    event.id in req.protected_event_ids
                    or getattr(event, "classification", None) == CommitmentClassification.PROTECTED_EXTERNAL
                    or event.attendees_count > 1
                    or not event.is_solo_flexible
                )
                if is_protected:
                    conflicting_ids.append(event.id)
                else:
                    affected_solo_ids.append(event.id)

        has_conflict = len(conflicting_ids) > 0
        reason = (
            f"Conflict detected with protected/multi-party events: {conflicting_ids}"
            if has_conflict
            else "Requirements satisfied; only flexible solo blocks affected."
        )

        report = ConflictReport(
            has_conflict=has_conflict,
            drift_detected=drift_detected,
            pre_buffer_window=pre_window,
            post_buffer_window=post_window,
            conflicting_event_ids=conflicting_ids,
            affected_solo_event_ids=affected_solo_ids,
            reason=reason,
        )

        plan = ActionPlan(
            commitment_id=commitment.id,
            calendar_event_id=commitment.anchor_event_id,
            new_start=fact.new_start_time,
            new_end=fact.new_end_time,
            pre_buffer_window=pre_window,
            post_buffer_window=post_window,
            affected_solo_event_ids=affected_solo_ids,
            requires_external_email=has_conflict,
            affects_protected_commitment=has_conflict,
        )

        return report, plan
