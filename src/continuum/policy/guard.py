"""Deterministic authority policy guard enforcing confidence != authority."""

from continuum.models.schemas import ActionPlan, Commitment, ExtractedEventFact, PolicyDecision
from continuum.models.state import AuthorityTier


class PolicyGuard:
    """Enforces rigid authority policies on proposed ActionPlans."""

    def evaluate_policy(
        self,
        plan: ActionPlan,
        commitment: Commitment,
        fact: ExtractedEventFact,
    ) -> PolicyDecision:
        """Evaluate whether Continuum is authorized to execute the action autonomously."""

        # Rule 1: Non-definitive proposals must never be autonomously applied
        if not fact.is_definitive:
            return PolicyDecision(
                tier=AuthorityTier.APPROVAL_REQUIRED,
                reason="Event is a proposal/inquiry, not a confirmed change.",
            )

        # Rule 2: Protected commitments cannot be moved or overridden autonomously
        if plan.affects_protected_commitment:
            return PolicyDecision(
                tier=AuthorityTier.APPROVAL_REQUIRED,
                reason="Action affects protected/multi-party commitments. User approval is mandatory.",
            )

        # Rule 3: Outgoing external emails require user approval
        if plan.requires_external_email:
            return PolicyDecision(
                tier=AuthorityTier.APPROVAL_REQUIRED,
                reason="Sending external communications requires explicit user clearance.",
            )

        # Rule 4: Safe autonomous clearance for solo blocks & buffer adjustments
        return PolicyDecision(
            tier=AuthorityTier.AUTONOMOUS_ALLOWED,
            reason="Action only shifts flexible solo focus blocks and travel buffers.",
        )
