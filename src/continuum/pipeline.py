"""Continuum End-to-End Reconciliation Pipeline with concurrency leases, escalation, and distributed tracing."""

import os
import uuid
from datetime import datetime, timezone
from typing import Any

from continuum.models.schemas import (
    Commitment,
    Requirement,
    ExtractedEventFact,
    AuditLedgerEntry,
    VerificationResult,
    PendingApproval,
    HumanDecision,
    HumanDecisionOption,
)
from continuum.models.state import (
    IntentionStatus,
    AuthorityTier,
    ActionClass,
    EscalationReason,
    LeaseStatus,
    DecisionStatus,
)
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
    log_escalation_required,
)


class ReconciliationPipeline:
    """Orchestrates the continuous state reconciliation causal chain with full traceability and concurrency safety."""

    def __init__(
        self,
        repository: StateRepository,
        calendar_adapter: CalendarAdapter,
        semantic_extractor: SemanticExtractor | None = None,
        worker_id: str | None = None,
        gmail_client: Any | None = None,
    ):
        self.repository = repository
        self.calendar_adapter = calendar_adapter
        self.semantic_extractor = semantic_extractor or SemanticExtractor()
        self.invariant_engine = InvariantEngine()
        self.policy_guard = PolicyGuard()
        self.verifier = ClosedLoopVerifier(calendar_adapter)
        self.worker_id = worker_id or os.environ.get("HOSTNAME") or f"worker_{uuid.uuid4().hex[:6]}"
        self.gmail_client = gmail_client

    def process_normalized_event(
        self,
        event: NormalizedEvent,
        reference_date: datetime | None = None,
        reconciliation_id: str | None = None,
    ) -> dict[str, Any]:
        """Process any normalized event regardless of source (Gmail, Simulator, Webhook)."""
        return self.process_incoming_event(
            source_message_id=event.source_event_id,
            raw_message_text=event.body,
            sender=event.sender,
            reference_date=reference_date,
            reconciliation_id=reconciliation_id,
        )

    def process_incoming_event(
        self,
        source_message_id: str,
        raw_message_text: str,
        sender: str = "Clinic Reception",
        reference_date: datetime | None = None,
        reconciliation_id: str | None = None,
    ) -> dict[str, Any]:
        """Process an incoming external event through the full reconciliation pipeline with concurrency leases."""
        recon_id = reconciliation_id or f"recon_{uuid.uuid4().hex[:10]}"
        causal_trace: list[str] = []
        causal_trace.append(f"1. EXTERNAL CHANGE RECEIVED: '{raw_message_text[:60]}...'")

        # Step 1: Ingress Idempotency & Concurrency Lease
        event_hash = compute_event_hash(source_message_id, raw_message_text)
        if self.repository.is_event_processed(event_hash):
            causal_trace.append(f"2. IDEMPOTENCY GUARD: Event {event_hash[:10]} already processed. Duplicate skipped.")
            return {
                "success": False,
                "status": "DUPLICATE_IGNORED",
                "reconciliation_id": recon_id,
                "causal_trace": causal_trace,
            }

        # Concurrency Lock: Try acquiring transactional lease
        lease_acquired = self.repository.acquire_event_lease(
            event_hash=event_hash,
            worker_id=self.worker_id,
            lease_duration_seconds=300,
        )
        if not lease_acquired:
            causal_trace.append(f"2. CONCURRENCY GUARD: Lease for {event_hash[:10]} is held by another active worker. Skipping duplicate race.")
            return {
                "success": False,
                "status": "CONCURRENT_LEASE_ACTIVE",
                "reconciliation_id": recon_id,
                "causal_trace": causal_trace,
            }

        causal_trace.append(f"2. EVENT INGESTED & LEASE CLAIMED: Hash: {event_hash[:10]}... (Reconciliation: {recon_id})")

        try:
            return self._execute_reconciliation(
                recon_id=recon_id,
                event_hash=event_hash,
                source_message_id=source_message_id,
                raw_message_text=raw_message_text,
                sender=sender,
                reference_date=reference_date,
                causal_trace=causal_trace,
            )
        finally:
            # Release or finalize lease
            self.repository.release_event_lease(event_hash, self.worker_id, status=LeaseStatus.RESOLVED)

    def _execute_reconciliation(
        self,
        recon_id: str,
        event_hash: str,
        source_message_id: str,
        raw_message_text: str,
        sender: str,
        reference_date: datetime | None,
        causal_trace: list[str],
    ) -> dict[str, Any]:
        """Internal execution of reconciliation logic."""

        # Step 2: Semantic Fact Extraction with Timezone Resolution
        try:
            fact = self.semantic_extractor.extract_fact(
                raw_message=raw_message_text,
                message_id=source_message_id,
                reference_date=reference_date,
                reconciliation_id=recon_id,
            )
            log_facts_extracted(
                event_id=source_message_id,
                event_type=fact.event_type.value,
                new_start=fact.new_start_time.isoformat(),
                new_end=fact.new_end_time.isoformat(),
                definitive=fact.is_definitive,
                reconciliation_id=recon_id,
            )
            causal_trace.append(
                f"3. GEMINI FACT EXTRACTION: {fact.event_type.value} -> New Time: "
                f"{fact.new_start_time.strftime('%H:%M')}-{fact.new_end_time.strftime('%H:%M')} UTC "
                f"(Definitive: {fact.is_definitive})"
            )
        except Exception as e:
            causal_trace.append(f"3. GEMINI FACT EXTRACTION FAILED: {str(e)}")
            is_retryable = any(tok in str(e).lower() for tok in ["503", "429", "timeout", "unavailable", "deadline"])
            return {
                "success": False,
                "status": "FAILED_RETRYABLE" if is_retryable else "PROCESSING_FAILED",
                "reconciliation_id": recon_id,
                "is_retryable": is_retryable,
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
                "reconciliation_id": recon_id,
                "causal_trace": causal_trace,
            }

        log_commitment_matched(source_message_id, matched_commitment.id, matched_commitment.title, reconciliation_id=recon_id)
        causal_trace.append(f"4. COMMITMENT MATCHED: '{matched_commitment.title}' (ID: {matched_commitment.id})")

        # Step 4: Requirement & Conflict Evaluation
        req = self.repository.get_requirement_for_commitment(matched_commitment.id)
        if not req:
            req = Requirement(commitment_id=matched_commitment.id, pre_buffer_minutes=30, post_buffer_minutes=30)

        # Query surrounding timeline including full travel buffer window
        pre_win, post_win = self.invariant_engine.calculate_travel_windows(fact, req)
        calendar_events = self.calendar_adapter.list_events(
            time_min=pre_win[0],
            time_max=post_win[1],
        )

        conflict_report, action_plan = self.invariant_engine.detect_conflicts(
            commitment=matched_commitment,
            req=req,
            fact=fact,
            calendar_events=calendar_events,
        )
        action_plan.reconciliation_id = recon_id

        if conflict_report.drift_detected:
            log_state_drift_detected(
                commitment_id=matched_commitment.id,
                old_start=matched_commitment.current_start.isoformat(),
                new_start=fact.new_start_time.isoformat(),
                pre_buffer=f"{conflict_report.pre_buffer_window[0].strftime('%H:%M')}-{conflict_report.pre_buffer_window[1].strftime('%H:%M')}",
                post_buffer=f"{conflict_report.post_buffer_window[0].strftime('%H:%M')}-{conflict_report.post_buffer_window[1].strftime('%H:%M')}",
                reconciliation_id=recon_id,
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
        log_policy_decision(
            commitment_id=matched_commitment.id,
            tier=policy_decision.tier.value,
            reason=policy_decision.reason,
            action_class=policy_decision.action_class.value,
            reconciliation_id=recon_id,
        )
        causal_trace.append(f"6. POLICY: {policy_decision.tier.value} ({policy_decision.reason})")

        action_results: list[dict] = []
        verification_result: VerificationResult | None = None
        final_status: IntentionStatus = matched_commitment.status

        # Step 6: Actuation (If Autonomous Allowed)
        if policy_decision.tier == AuthorityTier.AUTONOMOUS_ALLOWED:
            # 7. DIRECT CALENDAR GET (BEFORE STATE)
            before_event = self.calendar_adapter.get_event(matched_commitment.anchor_event_id)
            before_start_str = before_event.start_time.strftime('%H:%M') if before_event else 'None'
            before_end_str = before_event.end_time.strftime('%H:%M') if before_event else 'None'
            causal_trace.append(f"7. DIRECT CALENDAR GET (BEFORE): Start={before_start_str}, End={before_end_str} UTC")

            # 8. DIRECT CALENDAR PATCH (ACTION)
            write_ok = self.calendar_adapter.update_event_time(
                event_id=matched_commitment.anchor_event_id,
                new_start=action_plan.new_start,
                new_end=action_plan.new_end,
            )
            log_calendar_write(matched_commitment.id, matched_commitment.anchor_event_id, write_ok, reconciliation_id=recon_id)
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
                    f"8. DIRECT CALENDAR PATCH (ACTION): Patched event {matched_commitment.anchor_event_id} from "
                    f"{before_start_str}-{before_end_str} to "
                    f"{action_plan.new_start.strftime('%H:%M')}-{action_plan.new_end.strftime('%H:%M')} UTC"
                )

                # Step 7: Closed-Loop Read-Back Verification (Separate Direct GET)
                protected_checks = []
                if req.protected_event_ids:
                    for p_id in req.protected_event_ids:
                        p_ev = self.calendar_adapter.get_event(p_id)
                        if p_ev:
                            protected_checks.append((p_id, p_ev.start_time, p_ev.end_time))

                verification_result = self.verifier.verify_full_reconciliation_state(
                    anchor_event_id=matched_commitment.anchor_event_id,
                    expected_anchor_start=action_plan.new_start,
                    expected_anchor_end=action_plan.new_end,
                    pre_buffer_window=action_plan.pre_buffer_window,
                    post_buffer_window=action_plan.post_buffer_window,
                    protected_events_to_verify=protected_checks,
                )
                obs_start_str = verification_result.observed_start.strftime('%H:%M') if verification_result.observed_start else 'None'
                obs_end_str = verification_result.observed_end.strftime('%H:%M') if verification_result.observed_end else 'None'
                log_calendar_read_back(
                    commitment_id=matched_commitment.id,
                    event_id=matched_commitment.anchor_event_id,
                    verified=verification_result.verified,
                    observed_start=f"{obs_start_str}-{obs_end_str}",
                    reconciliation_id=recon_id,
                )
                causal_trace.append(
                    f"9. SEPARATE DIRECT CALENDAR GET (AFTER): Observed Start={obs_start_str}, End={obs_end_str} UTC"
                )
                causal_trace.append(f"10. VERIFIER COMPARISON: Target == Observed: {verification_result.verified}")

                if verification_result.verified:
                    causal_trace.append("11. VERIFICATION PASSED: Confirmed by independent Calendar GET.")
                    final_status = IntentionStatus.RESOLVED
                    causal_trace.append("12. RECONCILIATION RESOLVED: Commitment state updated.")

                    # Update persisted commitment state with transition history
                    matched_commitment.record_transition(
                        new_start=action_plan.new_start,
                        new_end=action_plan.new_end,
                        new_status=final_status,
                        note=f"Reconciled via external confirmation ({fact.summary_rationale})",
                        recon_id=recon_id,
                    )
                    self.repository.save_commitment(matched_commitment)
                else:
                    causal_trace.append(f"11. VERIFICATION FAILED: {verification_result.error_message}")
                    final_status = IntentionStatus.PENDING_RECONCILIATION
            else:
                causal_trace.append("8. GOOGLE CALENDAR WRITE FAILED: Actuator could not write to API.")
                final_status = IntentionStatus.PENDING_RECONCILIATION
        else:
            # Human Escalation Path: Do nothing + ask
            if action_plan.affects_protected_commitment or policy_decision.escalation_reason == EscalationReason.PROTECTED_EVENT:
                # Find details of conflicting protected event
                conflicting_title = "Protected Commitment"
                conflicting_time_str = ""
                if conflict_report.conflicting_event_ids:
                    matched_conflicts = [ev for ev in calendar_events if ev.id in conflict_report.conflicting_event_ids]
                    if matched_conflicts:
                        conflicting_title = matched_conflicts[0].summary or "Protected Commitment"
                        conflicting_time_str = f"{matched_conflicts[0].start_time.strftime('%H:%M')}–{matched_conflicts[0].end_time.strftime('%H:%M')} UTC"

                # Truthful external state update with transition history
                final_status = IntentionStatus.PENDING_RECONCILIATION
                matched_commitment.record_transition(
                    new_start=action_plan.new_start,
                    new_end=action_plan.new_end,
                    new_status=final_status,
                    note=f"Protected conflict detected with {conflicting_title}",
                    recon_id=recon_id,
                )
                self.repository.save_commitment(matched_commitment)

                time_range_str = f"{action_plan.new_start.strftime('%H:%M')}–{action_plan.new_end.strftime('%H:%M')} UTC"
                existing_decisions = [
                    d for d in self.repository.list_human_decisions(status=DecisionStatus.AWAITING_USER)
                    if d.commitment_id == matched_commitment.id and d.new_time_range == time_range_str
                ]
                if not existing_decisions:
                    decision = HumanDecision(
                        reconciliation_id=recon_id,
                        commitment_id=matched_commitment.id,
                        status=DecisionStatus.AWAITING_USER,
                        reason="PROTECTED_COMMITMENT_CONFLICT",
                        summary=f"Your {matched_commitment.title} now overlaps {conflicting_title}.",
                        new_time_range=time_range_str,
                        conflicting_event_title=conflicting_title,
                        conflicting_event_time=conflicting_time_str,
                        recommended_action="REQUEST_CLINIC_RESCHEDULE",
                        options=[
                            HumanDecisionOption(
                                action="REQUEST_CLINIC_RESCHEDULE",
                                label="Ask clinic to reschedule",
                                description="Ask the clinic for another available time while keeping the investor pitch protected.",
                            )
                        ],
                    )
                    self.repository.save_human_decision(decision)
                    decision_id = decision.id
                else:
                    decision_id = existing_decisions[0].id

                causal_trace.append(f"7. AUTONOMOUS ACTION DENIED: Protected commitment conflict detected ({conflicting_title}).")
                causal_trace.append(f"8. HUMAN DECISION CARD CREATED: '{decision_id}' awaiting user authority.")
            else:
                approval = PendingApproval(
                    reconciliation_id=recon_id,
                    commitment_id=matched_commitment.id,
                    reason=policy_decision.reason,
                    escalation_type=policy_decision.escalation_reason or EscalationReason.NON_DEFINITIVE,
                    proposed_start=action_plan.new_start,
                    proposed_end=action_plan.new_end,
                    status="PENDING",
                )
                self.repository.save_pending_approval(approval)
                causal_trace.append(f"7. AUTONOMOUS ACTION BLOCKED: Escalated to human approval record '{approval.id}'.")
                final_status = IntentionStatus.ESCALATION_REQUIRED

            log_escalation_required(matched_commitment.id, policy_decision.reason, recon_id, reconciliation_id=recon_id)

        # Step 8: Audit Ledger Persistence
        audit_entry = AuditLedgerEntry(
            reconciliation_id=recon_id,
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
        log_reconciliation_verified(matched_commitment.id, audit_entry.ledger_id, final_status.value, reconciliation_id=recon_id)
        causal_trace.append(f"12. AUDIT EVENT STORED: Ledger entry {audit_entry.ledger_id} saved.")

        return {
            "success": (final_status == IntentionStatus.RESOLVED),
            "status": final_status.value,
            "reconciliation_id": recon_id,
            "commitment_id": matched_commitment.id,
            "policy_tier": policy_decision.tier.value,
            "action_class": policy_decision.action_class.value,
            "verification": verification_result.model_dump() if verification_result else None,
            "audit_ledger_id": audit_entry.ledger_id,
            "causal_trace": causal_trace,
        }
