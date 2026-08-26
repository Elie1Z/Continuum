"""Deterministic authority policy guard enforcing confidence != authority and protected action classes."""

from continuum.models.schemas import ActionPlan, Commitment, ExtractedEventFact, PolicyDecision
from continuum.models.state import AuthorityTier, ActionClass, EscalationReason


class PolicyGuard:
    """Enforces rigid authority policies and protected action classes on proposed ActionPlans."""

    def evaluate_policy(
        self,
        plan: ActionPlan,
        commitment: Commitment,
        fact: ExtractedEventFact,
    ) -> PolicyDecision:
        """Evaluate whether Continuum is authorized to execute the action autonomously."""

        # Class 1: FORBIDDEN Actions
        # Unverified deletion or modifying entirely unrelated calendar events
        if not plan.calendar_event_id:
            return PolicyDecision(
                tier=AuthorityTier.APPROVAL_REQUIRED,
                action_class=ActionClass.FORBIDDEN,
                escalation_reason=EscalationReason.FORBIDDEN_ACTION,
                reason="Cannot mutate an event without a valid verified calendar anchor event ID.",
            )

        # Class 2: APPROVAL_REQUIRED (Human Escalation)
        # Rule A: Non-definitive proposals or inquiries
        if not fact.is_definitive:
            return PolicyDecision(
                tier=AuthorityTier.APPROVAL_REQUIRED,
                action_class=ActionClass.APPROVAL_REQUIRED,
                escalation_reason=EscalationReason.NON_DEFINITIVE,
                reason="Event is an inquiry or tentative proposal, not a confirmed change.",
            )

        # Rule B: Protected commitments
        if plan.affects_protected_commitment:
            return PolicyDecision(
                tier=AuthorityTier.APPROVAL_REQUIRED,
                action_class=ActionClass.APPROVAL_REQUIRED,
                escalation_reason=EscalationReason.PROTECTED_EVENT,
                reason="Action affects protected/multi-party commitments. User approval is mandatory.",
            )

        # Rule C: External outbound communications
        if plan.requires_external_email:
            return PolicyDecision(
                tier=AuthorityTier.APPROVAL_REQUIRED,
                action_class=ActionClass.APPROVAL_REQUIRED,
                escalation_reason=EscalationReason.MULTI_PARTY_CONFLICT,
                reason="Sending external communications requires explicit user clearance.",
            )

        # Rule D: Ambiguous evidence
        if not fact.anchor_reference:
            return PolicyDecision(
                tier=AuthorityTier.APPROVAL_REQUIRED,
                action_class=ActionClass.APPROVAL_REQUIRED,
                escalation_reason=EscalationReason.AMBIGUOUS_EVIDENCE,
                reason="Event lacks clear anchor reference.",
            )

        # Class 3: AUTO_ALLOWED
        # Safe autonomous clearance for solo blocks and travel buffer adjustments
        return PolicyDecision(
            tier=AuthorityTier.AUTONOMOUS_ALLOWED,
            action_class=ActionClass.AUTO_ALLOWED,
            escalation_reason=None,
            reason="Action only shifts flexible solo focus blocks and travel buffers.",
        )
