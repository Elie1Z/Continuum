"""Continuum End-to-End Reconciliation Pipeline."""

from datetime import datetime, timezone
from typing import Any

from continuum.models.schemas import (
    Commitment,
    Requirement,
    ExtractedEventFact,
    AuditLedgerEntry,
    VerificationResult,
)
from continuum.models.state import IntentionStatus, AuthorityTier
from continuum.semantic.extractor import SemanticExtractor
from continuum.engine.invariants import InvariantEngine
from continuum.policy.guard import PolicyGuard
from continuum.actuators.calendar import CalendarAdapter
from continuum.actuators.verifier import ClosedLoopVerifier
from continuum.storage.repository import StateRepository, compute_event_hash
from continuum.ingress.events import NormalizedEvent
from continuum.telemetry import (
    log_facts_extracted,
    log_commitment_matched,
    log_state_drift_detected,
    log_policy_decision,
    log_calendar_write,
    log_calendar_read_back,
    log_reconciliation_verified,
)


class ReconciliationPipeline:
    """Orchestrates the continuous state reconciliation causal chain."""

    def __init__(
        self,
        repository: StateRepository,
        calendar_adapter: CalendarAdapter,
        semantic_extractor: SemanticExtractor | None = None,
    ):
        self.repository = repository
        self.calendar_adapter = calendar_adapter
        self.semantic_extractor = semantic_extractor or SemanticExtractor()
        self.invariant_engine = InvariantEngine()
        self.policy_guard = PolicyGuard()
        self.verifier = ClosedLoopVerifier(calendar_adapter)

    def process_normalized_event(
        self,
        event: NormalizedEvent,
        reference_date: datetime | None = None,
    ) -> dict[str, Any]:
        """Process any normalized event regardless of source (Gmail, Simulator, Webhook)."""
        return self.process_incoming_event(
            source_message_id=event.source_event_id,
            raw_message_text=event.body,
            sender=event.sender,
            reference_date=reference_date,
        )

    def process_incoming_event(
        self,
        source_message_id: str,
        raw_message_text: str,
        sender: str = "Clinic Reception",
        reference_date: datetime | None = None,
    ) -> dict[str, Any]:
        """Process an incoming external event through the full reconciliation pipeline."""
        
        causal_trace: list[str] = []
        causal_trace.append(f"1. EXTERNAL CHANGE RECEIVED: '{raw_message_text[:60]}...'")

        # Step 1: Ingress Idempotency Check
        event_hash = compute_event_hash(source_message_id, raw_message_text)
        if self.repository.is_event_processed(event_hash):
            causal_trace.append(f"2. IDEMPOTENCY GUARD: Event {event_hash[:10]} already processed. Duplicate skipped.")
            return {
                "success": False,
                "status": "DUPLICATE_IGNORED",
                "causal_trace": causal_trace,
            }

        causal_trace.append(f"2. EVENT INGESTED: Ingested at unified boundary (Hash: {event_hash[:10]}...)")

        # Step 2: Gemini Semantic Fact Extraction
        try:
            fact = self.semantic_extractor.extract_fact(
                raw_message=raw_message_text,
                message_id=source_message_id,
                reference_date=reference_date,
            )
            log_facts_extracted(
                event_id=source_message_id,
                event_type=fact.event_type.value,
                new_start=fact.new_start_time.isoformat(),
                new_end=fact.new_end_time.isoformat(),
                definitive=fact.is_definitive,
            )
            causal_trace.append(
                f"3. GEMINI FACT EXTRACTION: {fact.event_type.value} -> New Time: "
                f"{fact.new_start_time.strftime('%H:%M')}-{fact.new_end_time.strftime('%H:%M')} "
                f"(Definitive: {fact.is_definitive})"
            )
        except Exception as e:
            causal_trace.append(f"3. GEMINI FACT EXTRACTION FAILED: {str(e)}")
            return {
                "success": False,
                "status": "EXTRACTION_FAILED",
                "error": str(e),
                "causal_trace": causal_trace,
            }

        # Step 3: Commitment Matching
        all_commitments = self.repository.list_commitments()
        matched_commitment = self.invariant_engine.match_commitment(fact, all_commitments)

        if not matched_commitment:
            causal_trace.append("4. COMMITMENT MATCH: No matching active commitment found.")
            return {
                "success": False,
                "status": "NO_MATCHING_COMMITMENT",
                "causal_trace": causal_trace,
            }

        log_commitment_matched(source_message_id, matched_commitment.id, matched_commitment.title)
        causal_trace.append(f"4. COMMITMENT MATCHED: '{matched_commitment.title}' (ID: {matched_commitment.id})")

        # Step 4: Requirement & Conflict Evaluation
        req = self.repository.get_requirement_for_commitment(matched_commitment.id)
        if not req:
            req = Requirement(commitment_id=matched_commitment.id, pre_buffer_minutes=30, post_buffer_minutes=30)

        # Query surrounding timeline
        calendar_events = self.calendar_adapter.list_events(
            time_min=fact.new_start_time,
            time_max=fact.new_end_time,
        )

        conflict_report, action_plan = self.invariant_engine.detect_conflicts(
            commitment=matched_commitment,
            req=req,
            fact=fact,
            calendar_events=calendar_events,
        )

        if conflict_report.drift_detected:
            log_state_drift_detected(
                commitment_id=matched_commitment.id,
                old_start=matched_commitment.current_start.isoformat(),
                new_start=fact.new_start_time.isoformat(),
                pre_buffer=f"{conflict_report.pre_buffer_window[0].strftime('%H:%M')}-{conflict_report.pre_buffer_window[1].strftime('%H:%M')}",
                post_buffer=f"{conflict_report.post_buffer_window[0].strftime('%H:%M')}-{conflict_report.post_buffer_window[1].strftime('%H:%M')}",
            )
            causal_trace.append(
                f"5. STATE DRIFT DETECTED: Anchor moved from {matched_commitment.current_start.strftime('%H:%M')} "
                f"to {fact.new_start_time.strftime('%H:%M')}. "
                f"Buffers required: {conflict_report.pre_buffer_window[0].strftime('%H:%M')}-{conflict_report.pre_buffer_window[1].strftime('%H:%M')} & "
                f"{conflict_report.post_buffer_window[0].strftime('%H:%M')}-{conflict_report.post_buffer_window[1].strftime('%H:%M')}"
            )
        else:
            causal_trace.append("5. NO STATE DRIFT: Invariants already satisfied.")

        # Step 5: Deterministic Policy Evaluation (Confidence != Authority)
        policy_decision = self.policy_guard.evaluate_policy(action_plan, matched_commitment, fact)
        log_policy_decision(matched_commitment.id, policy_decision.tier.value, policy_decision.reason)
        causal_trace.append(f"6. POLICY: {policy_decision.tier.value} ({policy_decision.reason})")

        action_results: list[dict] = []
        verification_result: VerificationResult | None = None
        final_status: IntentionStatus = matched_commitment.status

        # Step 6: Actuation (If Autonomous Allowed)
        if policy_decision.tier == AuthorityTier.AUTONOMOUS_ALLOWED:
            write_ok = self.calendar_adapter.update_event_time(
                event_id=matched_commitment.anchor_event_id,
                new_start=action_plan.new_start,
                new_end=action_plan.new_end,
            )
            log_calendar_write(matched_commitment.id, matched_commitment.anchor_event_id, write_ok)
            buffer_ids = self.calendar_adapter.create_or_update_buffers(
                commitment_id=matched_commitment.id,
                pre_window=action_plan.pre_buffer_window,
                post_window=action_plan.post_buffer_window,
            )
            action_results.append({
                "type": "CALENDAR_UPDATE",
                "write_success": write_ok,
                "buffers_created": buffer_ids,
            })

            if write_ok:
                causal_trace.append(
                    f"7. GOOGLE CALENDAR UPDATED: Patched event {matched_commitment.anchor_event_id} to "
                    f"{action_plan.new_start.strftime('%H:%M')}-{action_plan.new_end.strftime('%H:%M')}"
                )
                
                # Step 7: Closed-Loop Read-Back Verification
                verification_result = self.verifier.verify_calendar_state(
                    event_id=matched_commitment.anchor_event_id,
                    expected_start=action_plan.new_start,
                    expected_end=action_plan.new_end,
                )
                observed_str = (
                    f"{verification_result.observed_start.strftime('%H:%M')}-{verification_result.observed_end.strftime('%H:%M')}"
                    if verification_result.observed_start and verification_result.observed_end
                    else None
                )
                log_calendar_read_back(
                    commitment_id=matched_commitment.id,
                    event_id=matched_commitment.anchor_event_id,
                    verified=verification_result.verified,
                    observed_start=observed_str,
                )
                causal_trace.append(
                    f"8. GOOGLE CALENDAR READ BACK: Observed "
                    f"{verification_result.observed_start.strftime('%H:%M') if verification_result.observed_start else 'None'}-"
                    f"{verification_result.observed_end.strftime('%H:%M') if verification_result.observed_end else 'None'}"
                )

                if verification_result.verified:
                    causal_trace.append("9. READ-BACK COMPARISON: Target state equals actual calendar state.")
                    causal_trace.append("10. VERIFIED: Read-back verified against calendar.")
                    final_status = IntentionStatus.RESOLVED
                    causal_trace.append("11. RECONCILIATION RESOLVED: Commitment state updated.")
                    
                    # Update persisted commitment state
                    matched_commitment.current_start = action_plan.new_start
                    matched_commitment.current_end = action_plan.new_end
                    matched_commitment.status = final_status
                    self.repository.save_commitment(matched_commitment)
                else:
                    causal_trace.append(f"9. VERIFICATION FAILED: {verification_result.error_message}")
                    final_status = IntentionStatus.PENDING_RECONCILIATION
            else:
                causal_trace.append("7. GOOGLE CALENDAR WRITE FAILED: Actuator could not write to API.")
                final_status = IntentionStatus.PENDING_RECONCILIATION
        else:
            causal_trace.append("7. AUTONOMOUS ACTION BLOCKED: Escalated to human decision.")
            final_status = IntentionStatus.PENDING_RECONCILIATION

        # Step 8: Audit Ledger Persistence
        audit_entry = AuditLedgerEntry(
            intention_id=matched_commitment.id,
            triggering_event={
                "source_message_id": source_message_id,
                "raw_text": raw_message_text,
                "sender": sender,
            },
            extracted_fact=fact.model_dump(mode="json"),
            policy_decision=policy_decision.model_dump(mode="json"),
            actions_attempted=action_results,
            verification_result=verification_result.model_dump(mode="json") if verification_result else None,
            final_intention_status=final_status,
        )
        self.repository.append_audit_entry(audit_entry)
        self.repository.mark_event_processed(event_hash)
        log_reconciliation_verified(matched_commitment.id, audit_entry.ledger_id, final_status.value)
        causal_trace.append(f"12. AUDIT EVENT STORED: Ledger entry {audit_entry.ledger_id} saved.")

        return {
            "success": (final_status == IntentionStatus.RESOLVED),
            "status": final_status.value,
            "commitment_id": matched_commitment.id,
            "policy_tier": policy_decision.tier.value,
            "verification": verification_result.model_dump() if verification_result else None,
            "audit_ledger_id": audit_entry.ledger_id,
            "causal_trace": causal_trace,
        }
