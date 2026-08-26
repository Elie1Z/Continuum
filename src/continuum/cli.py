"""Developer CLI for running Continuum scenarios, Gmail watch, and inspecting causal chains."""

import sys
import os
import json
import base64
from datetime import datetime, timezone

from continuum.models.schemas import Commitment, Requirement, CalendarEvent
from continuum.models.state import IntentionStatus
from continuum.actuators.calendar import InMemoryCalendarAdapter
from continuum.storage.repository import InMemoryStateRepository
from continuum.pipeline import ReconciliationPipeline
from continuum.ingress.simulator import DeterministicEventSimulator
from continuum.ingress.gmail.client import MockGmailClient, LiveGmailClient
from continuum.ingress.gmail.checkpoint import GmailHistoryCheckpointManager
from continuum.ingress.gmail.source import GmailEventSource


def setup_baseline_environment(reference_date: datetime | None = None) -> tuple[ReconciliationPipeline, DeterministicEventSimulator]:
    """Initialize the standard demo environment with initial commitments and calendar state."""
    ref_dt = reference_date or datetime(2026, 8, 25, 12, 0, 0, tzinfo=timezone.utc)

    # 1. Google Calendar Initial Events
    events = [
        CalendarEvent(
            id="gcal_focus_work",
            summary="Deep Work / Solo Focus",
            start_time=datetime(ref_dt.year, ref_dt.month, ref_dt.day, 12, 0, 0, tzinfo=timezone.utc),
            end_time=datetime(ref_dt.year, ref_dt.month, ref_dt.day, 13, 30, 0, tzinfo=timezone.utc),
            is_solo_flexible=True,
            attendees_count=1,
        ),
        CalendarEvent(
            id="gcal_dr_smith_exam",
            summary="Cardiology Exam with Dr. Smith",
            start_time=datetime(ref_dt.year, ref_dt.month, ref_dt.day, 14, 0, 0, tzinfo=timezone.utc),
            end_time=datetime(ref_dt.year, ref_dt.month, ref_dt.day, 15, 0, 0, tzinfo=timezone.utc),
            is_solo_flexible=False,
            attendees_count=2,
            is_continuum_managed=True,
        ),
        CalendarEvent(
            id="gcal_investor_pitch",
            summary="Series A Investor Pitch",
            start_time=datetime(ref_dt.year, ref_dt.month, ref_dt.day, 16, 0, 0, tzinfo=timezone.utc),
            end_time=datetime(ref_dt.year, ref_dt.month, ref_dt.day, 17, 0, 0, tzinfo=timezone.utc),
            is_solo_flexible=False,
            attendees_count=4,
        ),
    ]
    calendar_adapter = InMemoryCalendarAdapter(events)

    # 2. State Repository & Commitment
    repo = InMemoryStateRepository()
    commitment = Commitment(
        id="intent_cardiology_dr_smith",
        title="Cardiology Exam with Dr. Smith",
        commitment_type="MEDICAL_APPOINTMENT",
        anchor_event_id="gcal_dr_smith_exam",
        current_start=datetime(ref_dt.year, ref_dt.month, ref_dt.day, 14, 0, 0, tzinfo=timezone.utc),
        current_end=datetime(ref_dt.year, ref_dt.month, ref_dt.day, 15, 0, 0, tzinfo=timezone.utc),
        status=IntentionStatus.RECONCILED,
        is_hard_anchor=True,
        entity_aliases=["Dr. Smith", "Cardiology Exam", "Cardiology Center"],
    )
    req = Requirement(
        commitment_id=commitment.id,
        pre_buffer_minutes=30,
        post_buffer_minutes=30,
        protected_event_ids=["gcal_investor_pitch"],
    )
    repo.save_commitment(commitment)
    repo.save_requirement(req)

    # 3. Pipeline & Simulator
    pipeline = ReconciliationPipeline(repository=repo, calendar_adapter=calendar_adapter)
    simulator = DeterministicEventSimulator(pipeline)
    return pipeline, simulator


def run_gmail_pubsub_scenario():
    """Run the Phase 2 real Gmail push notification scenario."""
    ref_dt = datetime(2026, 8, 25, 12, 0, 0, tzinfo=timezone.utc)
    pipeline, _ = setup_baseline_environment(ref_dt)

    mock_gmail = MockGmailClient()
    checkpoint_mgr = GmailHistoryCheckpointManager(pipeline.repository)
    gmail_source = GmailEventSource(pipeline=pipeline, gmail_client=mock_gmail, checkpoint_manager=checkpoint_mgr)

    email_account = "alex@company.com"

    print("=" * 70)
    print("CONTINUUM RECONCILIATION ENGINE - PHASE 2 GMAIL PUSH DEMO")
    print("Trigger: Email arrives in Gmail -> Pub/Sub Push -> History -> Reconciled")
    print("=" * 70)

    # Step A: Baseline Watch Checkpoint
    print("\n[Step A] Establishing mailbox baseline checkpoint (historyId: 1000)...")
    init_payload = {
        "message": {
            "data": base64.b64encode(json.dumps({"emailAddress": email_account, "historyId": 1000}).encode()).decode(),
            "messageId": "ps_init_01",
        }
    }
    gmail_source.handle_pubsub_push(init_payload)

    # Step B: Clinic sends email
    print("[Step B] Clinic sends reschedule email to alex@company.com...")
    new_hist_id = mock_gmail.add_simulated_email(
        message_id="msg_gmail_clinic_reschedule",
        sender="Clinic Reception <reception@cardiology-center.org>",
        subject="Notice: Your Cardiology Appointment Today Has Moved",
        body_text="Notice: Dr. Smith's schedule has opened up early. Your Cardiology Exam has been moved from 2:00 PM to 1:00 PM today.",
    )

    # Step C: Pub/Sub pushes notification
    print(f"[Step C] Google Cloud Pub/Sub pushes mailbox notification (historyId: {new_hist_id})...")
    push_payload = {
        "message": {
            "data": base64.b64encode(json.dumps({"emailAddress": email_account, "historyId": new_hist_id}).encode()).decode(),
            "messageId": "ps_event_9821a",
        }
    }

    push_result = gmail_source.handle_pubsub_push(push_payload)
    recon_result = push_result["results"][0]["reconciliation"]

    print("\n" + "-" * 70)
    print("EXECUTION CAUSAL CHAIN (Zero user prompts involved):")
    print("-" * 70)
    for i, step in enumerate(recon_result["causal_trace"], 1):
        print(f"  [{i:02d}] {step}")

    print("-" * 70)
    print("PHASE 2 SUMMARY:")
    print(f"  Event Source:              Google Cloud Pub/Sub -> Gmail history.list")
    print(f"  Target Mailbox:            {email_account}")
    print(f"  History Delta Processed:   {new_hist_id}")
    print(f"  Commitment ID:             {recon_result['commitment_id']}")
    print(f"  Final Intention Status:    {recon_result['status']}")
    print(f"  Audit Ledger ID:           {recon_result['audit_ledger_id']}")
    print("=" * 70)


def run_safe_scenario():
    """Run the safe autonomous doctor reschedule scenario (Simulator fallback)."""
    ref_dt = datetime(2026, 8, 25, 12, 0, 0, tzinfo=timezone.utc)
    pipeline, simulator = setup_baseline_environment(ref_dt)

    print("=" * 70)
    print("CONTINUUM RECONCILIATION ENGINE - SIMULATOR FALLBACK DEMO")
    print("Scenario: Doctor Reschedule (14:00 -> 13:00)")
    print("=" * 70)

    result = simulator.inject_safe_doctor_reschedule(reference_date=ref_dt)

    print("\n" + "-" * 70)
    print("EXECUTION CAUSAL CHAIN:")
    print("-" * 70)
    for i, step in enumerate(result["causal_trace"], 1):
        print(f"  [{i:02d}] {step}")

    print("-" * 70)
    print("RESULT:")
    print(f"  Final Intention Status:  {result['status']}")
    print(f"  Commitment ID:           {result['commitment_id']}")
    print(f"  Policy Decision:         {result['policy_tier']}")
    print(f"  Audit Ledger ID:         {result['audit_ledger_id']}")
    print("=" * 70)


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "simulator":
        run_safe_scenario()
    else:
        run_gmail_pubsub_scenario()
