"""Persistence repository for commitments, requirements, deduplication, leases, and audit ledger."""

import os
import json
import uuid
import hashlib
import tempfile
import logging
from datetime import datetime, timezone, timedelta
from continuum.models.schemas import (
    Commitment,
    Requirement,
    AuditLedgerEntry,
    PendingApproval,
    EventLease,
    HumanDecision,
)
from continuum.models.state import LeaseStatus, EscalationReason, DecisionStatus

logger = logging.getLogger(__name__)


class StateRepository:
    """Interface for Continuum state, leases, and audit ledger persistence."""

    def save_commitment(self, commitment: Commitment) -> None:
        raise NotImplementedError

    def get_commitment(self, commitment_id: str) -> Commitment | None:
        raise NotImplementedError

    def list_commitments(self) -> list[Commitment]:
        raise NotImplementedError

    def save_requirement(self, requirement: Requirement) -> None:
        raise NotImplementedError

    def get_requirement_for_commitment(self, commitment_id: str) -> Requirement | None:
        raise NotImplementedError

    def is_event_processed(self, event_hash: str) -> bool:
        raise NotImplementedError

    def mark_event_processed(self, event_hash: str) -> None:
        raise NotImplementedError

    def append_audit_entry(self, entry: AuditLedgerEntry) -> None:
        raise NotImplementedError

    def get_audit_entry(self, ledger_id: str) -> AuditLedgerEntry | None:
        raise NotImplementedError

    def get_audit_trail(self, intention_id: str | None = None) -> list[AuditLedgerEntry]:
        raise NotImplementedError

    def save_mailbox_checkpoint(self, email: str, last_history_id: str, watch_expiration: int | None = None) -> None:
        raise NotImplementedError

    def get_mailbox_checkpoint(self, email: str) -> dict | None:
        raise NotImplementedError

    # Concurrency control & distributed leases
    def acquire_event_lease(self, event_hash: str, worker_id: str, lease_duration_seconds: int = 300) -> bool:
        raise NotImplementedError

    def release_event_lease(self, event_hash: str, worker_id: str, status: LeaseStatus = LeaseStatus.RESOLVED) -> None:
        raise NotImplementedError

    def get_event_lease(self, event_hash: str) -> EventLease | None:
        raise NotImplementedError

    def clean_expired_leases(self) -> int:
        raise NotImplementedError

    # Human escalation / approvals / decisions
    def save_pending_approval(self, approval: PendingApproval) -> None:
        raise NotImplementedError

    def get_pending_approval(self, approval_id: str) -> PendingApproval | None:
        raise NotImplementedError

    def list_pending_approvals(self, status: str | None = None) -> list[PendingApproval]:
        raise NotImplementedError

    def update_pending_approval_status(self, approval_id: str, new_status: str) -> bool:
        raise NotImplementedError

    def save_human_decision(self, decision: HumanDecision) -> None:
        raise NotImplementedError

    def get_human_decision(self, decision_id: str) -> HumanDecision | None:
        raise NotImplementedError

    def list_human_decisions(self, status: DecisionStatus | str | None = None) -> list[HumanDecision]:
        raise NotImplementedError

    def update_human_decision(self, decision: HumanDecision) -> bool:
        raise NotImplementedError

    # Dead-letter storage
    def save_dead_letter(self, source: str, payload: dict, error_message: str, is_retryable: bool) -> str:
        raise NotImplementedError

    def list_dead_letters(self) -> list[dict]:
        raise NotImplementedError


class InMemoryStateRepository(StateRepository):
    """In-memory implementation of StateRepository for testing and local execution."""

    def __init__(self):
        self.commitments: dict[str, Commitment] = {}
        self.requirements: dict[str, Requirement] = {}
        self.processed_hashes: set[str] = set()
        self.audit_ledger: list[AuditLedgerEntry] = []
        self.mailbox_checkpoints: dict[str, dict] = {}
        self.leases: dict[str, EventLease] = {}
        self.pending_approvals: dict[str, PendingApproval] = {}
        self.human_decisions: dict[str, HumanDecision] = {}
        self.dead_letters: list[dict] = []

    def save_commitment(self, commitment: Commitment) -> None:
        self.commitments[commitment.id] = commitment

    def get_commitment(self, commitment_id: str) -> Commitment | None:
        return self.commitments.get(commitment_id)

    def list_commitments(self) -> list[Commitment]:
        return list(self.commitments.values())

    def save_requirement(self, requirement: Requirement) -> None:
        self.requirements[requirement.commitment_id] = requirement

    def get_requirement_for_commitment(self, commitment_id: str) -> Requirement | None:
        return self.requirements.get(commitment_id)

    def is_event_processed(self, event_hash: str) -> bool:
        return event_hash in self.processed_hashes

    def mark_event_processed(self, event_hash: str) -> None:
        self.processed_hashes.add(event_hash)

    def append_audit_entry(self, entry: AuditLedgerEntry) -> None:
        self.audit_ledger.append(entry)

    def get_audit_entry(self, ledger_id: str) -> AuditLedgerEntry | None:
        for entry in self.audit_ledger:
            if entry.ledger_id == ledger_id:
                return entry
        return None

    def get_audit_trail(self, intention_id: str | None = None) -> list[AuditLedgerEntry]:
        if intention_id:
            return [e for e in self.audit_ledger if e.intention_id == intention_id]
        return list(self.audit_ledger)

    def save_mailbox_checkpoint(self, email: str, last_history_id: str, watch_expiration: int | None = None) -> None:
        self.mailbox_checkpoints[email] = {
            "email": email,
            "last_history_id": str(last_history_id),
            "watch_expiration": watch_expiration,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }

    def get_mailbox_checkpoint(self, email: str) -> dict | None:
        return self.mailbox_checkpoints.get(email)

    def acquire_event_lease(self, event_hash: str, worker_id: str, lease_duration_seconds: int = 300) -> bool:
        now = datetime.now(timezone.utc)
        if event_hash in self.leases:
            lease = self.leases[event_hash]
            if lease.status in (LeaseStatus.RESOLVED, LeaseStatus.CLAIMED, LeaseStatus.PROCESSING):
                if lease.expires_at > now:
                    return False  # Active lease owned by worker
                # Lease expired: recover safely
                logger.warning(f"Lease for {event_hash} expired. Recovering lease for worker {worker_id}.")

        expires = now + timedelta(seconds=lease_duration_seconds)
        self.leases[event_hash] = EventLease(
            event_hash=event_hash,
            worker_id=worker_id,
            acquired_at=now,
            expires_at=expires,
            status=LeaseStatus.CLAIMED,
        )
        return True

    def release_event_lease(self, event_hash: str, worker_id: str, status: LeaseStatus = LeaseStatus.RESOLVED) -> None:
        if event_hash in self.leases:
            lease = self.leases[event_hash]
            lease.status = status

    def get_event_lease(self, event_hash: str) -> EventLease | None:
        return self.leases.get(event_hash)

    def clean_expired_leases(self) -> int:
        now = datetime.now(timezone.utc)
        count = 0
        for k, v in list(self.leases.items()):
            if v.expires_at <= now and v.status == LeaseStatus.CLAIMED:
                v.status = LeaseStatus.EXPIRED
                count += 1
        return count

    def save_pending_approval(self, approval: PendingApproval) -> None:
        self.pending_approvals[approval.id] = approval

    def get_pending_approval(self, approval_id: str) -> PendingApproval | None:
        return self.pending_approvals.get(approval_id)

    def list_pending_approvals(self, status: str | None = None) -> list[PendingApproval]:
        if status:
            return [a for a in self.pending_approvals.values() if a.status == status]
        return list(self.pending_approvals.values())

    def update_pending_approval_status(self, approval_id: str, new_status: str) -> bool:
        if approval_id in self.pending_approvals:
            self.pending_approvals[approval_id].status = new_status
            return True
        return False

    def save_human_decision(self, decision: HumanDecision) -> None:
        self.human_decisions[decision.id] = decision

    def get_human_decision(self, decision_id: str) -> HumanDecision | None:
        return self.human_decisions.get(decision_id)

    def list_human_decisions(self, status: DecisionStatus | str | None = None) -> list[HumanDecision]:
        if status:
            val = status.value if hasattr(status, "value") else str(status)
            return [d for d in self.human_decisions.values() if d.status == val or d.status == status]
        return list(self.human_decisions.values())

    def update_human_decision(self, decision: HumanDecision) -> bool:
        if decision.id in self.human_decisions:
            self.human_decisions[decision.id] = decision
            return True
        self.human_decisions[decision.id] = decision
        return True

    def save_dead_letter(self, source: str, payload: dict, error_message: str, is_retryable: bool) -> str:
        dl_id = f"dl_{uuid.uuid4().hex[:8]}"
        self.dead_letters.append({
            "id": dl_id,
            "source": source,
            "payload": payload,
            "error_message": error_message,
            "is_retryable": is_retryable,
            "created_at": datetime.now(timezone.utc).isoformat(),
        })
        return dl_id

    def list_dead_letters(self) -> list[dict]:
        return list(self.dead_letters)


class DurableJsonStateRepository(StateRepository):
    """Durable JSON-file backed repository surviving process restarts (for local/test environments)."""

    def __init__(self, file_path: str = "continuum_state.json"):
        self.file_path = file_path
        self.commitments: dict[str, Commitment] = {}
        self.requirements: dict[str, Requirement] = {}
        self.processed_hashes: set[str] = set()
        self.audit_ledger: list[AuditLedgerEntry] = []
        self.mailbox_checkpoints: dict[str, dict] = {}
        self.leases: dict[str, EventLease] = {}
        self.pending_approvals: dict[str, PendingApproval] = {}
        self.human_decisions: dict[str, HumanDecision] = {}
        self.dead_letters: list[dict] = []
        self._load_from_disk()

    def _load_from_disk(self) -> None:
        if not os.path.exists(self.file_path):
            return
        try:
            with open(self.file_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            self.commitments = {
                k: Commitment.model_validate(v)
                for k, v in data.get("commitments", {}).items()
            }
            self.requirements = {
                k: Requirement.model_validate(v)
                for k, v in data.get("requirements", {}).items()
            }
            self.processed_hashes = set(data.get("processed_hashes", []))
            self.audit_ledger = [
                AuditLedgerEntry.model_validate(e)
                for e in data.get("audit_ledger", [])
            ]
            self.mailbox_checkpoints = data.get("mailbox_checkpoints", {})
            self.leases = {
                k: EventLease.model_validate(v)
                for k, v in data.get("leases", {}).items()
            }
            self.pending_approvals = {
                k: PendingApproval.model_validate(v)
                for k, v in data.get("pending_approvals", {}).items()
            }
            self.human_decisions = {
                k: HumanDecision.model_validate(v)
                for k, v in data.get("human_decisions", {}).items()
            }
            self.dead_letters = data.get("dead_letters", [])
            logger.info(f"Loaded durable state from '{self.file_path}'.")
        except Exception as e:
            logger.error(f"Failed to read durable state from '{self.file_path}': {e}")

    def _persist_to_disk(self) -> None:
        """Atomically persist repository state to disk."""
        data = {
            "commitments": {k: v.model_dump(mode="json") for k, v in self.commitments.items()},
            "requirements": {k: v.model_dump(mode="json") for k, v in self.requirements.items()},
            "processed_hashes": list(self.processed_hashes),
            "audit_ledger": [e.model_dump(mode="json") for e in self.audit_ledger],
            "mailbox_checkpoints": self.mailbox_checkpoints,
            "leases": {k: v.model_dump(mode="json") for k, v in self.leases.items()},
            "pending_approvals": {k: v.model_dump(mode="json") for k, v in self.pending_approvals.items()},
            "human_decisions": {k: v.model_dump(mode="json") for k, v in self.human_decisions.items()},
            "dead_letters": self.dead_letters,
            "last_persisted": datetime.now(timezone.utc).isoformat(),
        }
        dir_name = os.path.dirname(os.path.abspath(self.file_path))
        os.makedirs(dir_name, exist_ok=True)
        with tempfile.NamedTemporaryFile("w", dir=dir_name, delete=False, encoding="utf-8") as tmp:
            json.dump(data, tmp, indent=2)
            tmp_path = tmp.name
        os.replace(tmp_path, self.file_path)

    def save_commitment(self, commitment: Commitment) -> None:
        self.commitments[commitment.id] = commitment
        self._persist_to_disk()

    def get_commitment(self, commitment_id: str) -> Commitment | None:
        return self.commitments.get(commitment_id)

    def list_commitments(self) -> list[Commitment]:
        return list(self.commitments.values())

    def save_requirement(self, requirement: Requirement) -> None:
        self.requirements[requirement.commitment_id] = requirement
        self._persist_to_disk()

    def get_requirement_for_commitment(self, commitment_id: str) -> Requirement | None:
        return self.requirements.get(commitment_id)

    def is_event_processed(self, event_hash: str) -> bool:
        return event_hash in self.processed_hashes

    def mark_event_processed(self, event_hash: str) -> None:
        self.processed_hashes.add(event_hash)
        self._persist_to_disk()

    def append_audit_entry(self, entry: AuditLedgerEntry) -> None:
        self.audit_ledger.append(entry)
        self._persist_to_disk()

    def get_audit_entry(self, ledger_id: str) -> AuditLedgerEntry | None:
        for entry in self.audit_ledger:
            if entry.ledger_id == ledger_id:
                return entry
        return None

    def get_audit_trail(self, intention_id: str | None = None) -> list[AuditLedgerEntry]:
        if intention_id:
            return [e for e in self.audit_ledger if e.intention_id == intention_id]
        return list(self.audit_ledger)

    def save_mailbox_checkpoint(self, email: str, last_history_id: str, watch_expiration: int | None = None) -> None:
        self.mailbox_checkpoints[email] = {
            "email": email,
            "last_history_id": str(last_history_id),
            "watch_expiration": watch_expiration,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
        self._persist_to_disk()

    def get_mailbox_checkpoint(self, email: str) -> dict | None:
        return self.mailbox_checkpoints.get(email)

    def acquire_event_lease(self, event_hash: str, worker_id: str, lease_duration_seconds: int = 300) -> bool:
        now = datetime.now(timezone.utc)
        if event_hash in self.leases:
            lease = self.leases[event_hash]
            if lease.status in (LeaseStatus.RESOLVED, LeaseStatus.CLAIMED, LeaseStatus.PROCESSING):
                if lease.expires_at > now:
                    return False
                logger.warning(f"Lease for {event_hash} expired. Recovering lease for worker {worker_id}.")

        expires = now + timedelta(seconds=lease_duration_seconds)
        self.leases[event_hash] = EventLease(
            event_hash=event_hash,
            worker_id=worker_id,
            acquired_at=now,
            expires_at=expires,
            status=LeaseStatus.CLAIMED,
        )
        self._persist_to_disk()
        return True

    def release_event_lease(self, event_hash: str, worker_id: str, status: LeaseStatus = LeaseStatus.RESOLVED) -> None:
        if event_hash in self.leases:
            self.leases[event_hash].status = status
            self._persist_to_disk()

    def get_event_lease(self, event_hash: str) -> EventLease | None:
        return self.leases.get(event_hash)

    def clean_expired_leases(self) -> int:
        now = datetime.now(timezone.utc)
        count = 0
        for k, v in list(self.leases.items()):
            if v.expires_at <= now and v.status == LeaseStatus.CLAIMED:
                v.status = LeaseStatus.EXPIRED
                count += 1
        if count > 0:
            self._persist_to_disk()
        return count

    def save_pending_approval(self, approval: PendingApproval) -> None:
        self.pending_approvals[approval.id] = approval
        self._persist_to_disk()

    def get_pending_approval(self, approval_id: str) -> PendingApproval | None:
        return self.pending_approvals.get(approval_id)

    def list_pending_approvals(self, status: str | None = None) -> list[PendingApproval]:
        if status:
            return [a for a in self.pending_approvals.values() if a.status == status]
        return list(self.pending_approvals.values())

    def update_pending_approval_status(self, approval_id: str, new_status: str) -> bool:
        if approval_id in self.pending_approvals:
            self.pending_approvals[approval_id].status = new_status
            self._persist_to_disk()
            return True
        return False

    def save_human_decision(self, decision: HumanDecision) -> None:
        self.human_decisions[decision.id] = decision
        self._persist_to_disk()

    def get_human_decision(self, decision_id: str) -> HumanDecision | None:
        return self.human_decisions.get(decision_id)

    def list_human_decisions(self, status: DecisionStatus | str | None = None) -> list[HumanDecision]:
        if status:
            val = status.value if hasattr(status, "value") else str(status)
            return [d for d in self.human_decisions.values() if d.status == val or d.status == status]
        return list(self.human_decisions.values())

    def update_human_decision(self, decision: HumanDecision) -> bool:
        self.human_decisions[decision.id] = decision
        self._persist_to_disk()
        return True

    def save_dead_letter(self, source: str, payload: dict, error_message: str, is_retryable: bool) -> str:
        dl_id = f"dl_{uuid.uuid4().hex[:8]}"
        self.dead_letters.append({
            "id": dl_id,
            "source": source,
            "payload": payload,
            "error_message": error_message,
            "is_retryable": is_retryable,
            "created_at": datetime.now(timezone.utc).isoformat(),
        })
        self._persist_to_disk()
        return dl_id

    def list_dead_letters(self) -> list[dict]:
        return list(self.dead_letters)


class FirestoreStateRepository(StateRepository):
    """Production managed Firestore repository with distributed transaction leases."""

    def __init__(self, project_id: str | None = None, database_id: str = "(default)"):
        self.project_id = project_id or os.environ.get("GOOGLE_CLOUD_PROJECT") or "continuum-506708"
        self.database_id = database_id
        try:
            from google.cloud import firestore
            self.client = firestore.Client(project=self.project_id, database=self.database_id)
            logger.info(f"Initialized FirestoreStateRepository on project '{self.project_id}'.")
        except Exception as e:
            raise RuntimeError(f"FATAL: Failed to connect to Firestore backend in live mode: {e}")

    def save_commitment(self, commitment: Commitment) -> None:
        doc_ref = self.client.collection("continuum_commitments").document(commitment.id)
        doc_ref.set(commitment.model_dump(mode="json"))

    def get_commitment(self, commitment_id: str) -> Commitment | None:
        doc = self.client.collection("continuum_commitments").document(commitment_id).get()
        if doc.exists:
            return Commitment.model_validate(doc.to_dict())
        return None

    def list_commitments(self) -> list[Commitment]:
        docs = self.client.collection("continuum_commitments").stream()
        return [Commitment.model_validate(d.to_dict()) for d in docs]

    def save_requirement(self, requirement: Requirement) -> None:
        doc_ref = self.client.collection("continuum_requirements").document(requirement.commitment_id)
        doc_ref.set(requirement.model_dump(mode="json"))

    def get_requirement_for_commitment(self, commitment_id: str) -> Requirement | None:
        doc = self.client.collection("continuum_requirements").document(commitment_id).get()
        if doc.exists:
            return Requirement.model_validate(doc.to_dict())
        return None

    def is_event_processed(self, event_hash: str) -> bool:
        doc = self.client.collection("continuum_processed_events").document(event_hash).get()
        return doc.exists

    def mark_event_processed(self, event_hash: str) -> None:
        doc_ref = self.client.collection("continuum_processed_events").document(event_hash)
        doc_ref.set({"event_hash": event_hash, "processed_at": datetime.now(timezone.utc).isoformat()})

    def append_audit_entry(self, entry: AuditLedgerEntry) -> None:
        doc_ref = self.client.collection("continuum_audit_ledger").document(entry.ledger_id)
        doc_ref.set(entry.model_dump(mode="json"))

    def get_audit_entry(self, ledger_id: str) -> AuditLedgerEntry | None:
        doc = self.client.collection("continuum_audit_ledger").document(ledger_id).get()
        if doc.exists:
            return AuditLedgerEntry.model_validate(doc.to_dict())
        return None

    def get_audit_trail(self, intention_id: str | None = None) -> list[AuditLedgerEntry]:
        col = self.client.collection("continuum_audit_ledger")
        if intention_id:
            query = col.where("intention_id", "==", intention_id)
            docs = query.stream()
        else:
            docs = col.stream()
        return [AuditLedgerEntry.model_validate(d.to_dict()) for d in docs]

    def save_mailbox_checkpoint(self, email: str, last_history_id: str, watch_expiration: int | None = None) -> None:
        doc_ref = self.client.collection("continuum_mailbox_checkpoints").document(email)
        doc_ref.set({
            "email": email,
            "last_history_id": str(last_history_id),
            "watch_expiration": watch_expiration,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        })

    def get_mailbox_checkpoint(self, email: str) -> dict | None:
        doc = self.client.collection("continuum_mailbox_checkpoints").document(email).get()
        if doc.exists:
            return doc.to_dict()
        return None

    def acquire_event_lease(self, event_hash: str, worker_id: str, lease_duration_seconds: int = 300) -> bool:
        """Acquire lease via Firestore transaction to prevent multi-worker race conditions."""
        from google.cloud import firestore
        transaction = self.client.transaction()
        lease_ref = self.client.collection("continuum_leases").document(event_hash)

        @firestore.transactional
        def _txn_acquire(txn):
            snapshot = lease_ref.get(transaction=txn)
            now = datetime.now(timezone.utc)
            if snapshot.exists:
                data = snapshot.to_dict()
                expires_at = datetime.fromisoformat(data["expires_at"])
                status = data.get("status", "CLAIMED")
                if status in ("RESOLVED", "CLAIMED", "PROCESSING") and expires_at > now:
                    return False  # Active lease owned by another worker

            expires = now + timedelta(seconds=lease_duration_seconds)
            txn.set(lease_ref, {
                "event_hash": event_hash,
                "worker_id": worker_id,
                "acquired_at": now.isoformat(),
                "expires_at": expires.isoformat(),
                "status": "CLAIMED",
            })
            return True

        try:
            return _txn_acquire(transaction)
        except Exception as e:
            logger.error(f"Firestore transaction lease acquisition failed for {event_hash}: {e}")
            return False

    def release_event_lease(self, event_hash: str, worker_id: str, status: LeaseStatus = LeaseStatus.RESOLVED) -> None:
        lease_ref = self.client.collection("continuum_leases").document(event_hash)
        lease_ref.update({"status": status.value})

    def get_event_lease(self, event_hash: str) -> EventLease | None:
        doc = self.client.collection("continuum_leases").document(event_hash).get()
        if doc.exists:
            return EventLease.model_validate(doc.to_dict())
        return None

    def clean_expired_leases(self) -> int:
        now = datetime.now(timezone.utc).isoformat()
        query = self.client.collection("continuum_leases").where("status", "==", "CLAIMED").where("expires_at", "<=", now)
        docs = query.stream()
        count = 0
        for doc in docs:
            doc.reference.update({"status": LeaseStatus.EXPIRED.value})
            count += 1
        return count

    def save_pending_approval(self, approval: PendingApproval) -> None:
        doc_ref = self.client.collection("continuum_pending_approvals").document(approval.id)
        doc_ref.set(approval.model_dump(mode="json"))

    def get_pending_approval(self, approval_id: str) -> PendingApproval | None:
        doc = self.client.collection("continuum_pending_approvals").document(approval_id).get()
        if doc.exists:
            return PendingApproval.model_validate(doc.to_dict())
        return None

    def list_pending_approvals(self, status: str | None = None) -> list[PendingApproval]:
        col = self.client.collection("continuum_pending_approvals")
        if status:
            query = col.where("status", "==", status)
            docs = query.stream()
        else:
            docs = col.stream()
        return [PendingApproval.model_validate(d.to_dict()) for d in docs]

    def update_pending_approval_status(self, approval_id: str, new_status: str) -> bool:
        doc_ref = self.client.collection("continuum_pending_approvals").document(approval_id)
        doc = doc_ref.get()
        if doc.exists:
            doc_ref.update({"status": new_status})
            return True
        return False

    def save_human_decision(self, decision: HumanDecision) -> None:
        doc_ref = self.client.collection("continuum_decisions").document(decision.id)
        doc_ref.set(decision.model_dump(mode="json"))

    def get_human_decision(self, decision_id: str) -> HumanDecision | None:
        doc = self.client.collection("continuum_decisions").document(decision_id).get()
        if doc.exists:
            return HumanDecision.model_validate(doc.to_dict())
        return None

    def list_human_decisions(self, status: DecisionStatus | str | None = None) -> list[HumanDecision]:
        col = self.client.collection("continuum_decisions")
        if status:
            val = status.value if hasattr(status, "value") else str(status)
            query = col.where("status", "==", val)
            docs = query.stream()
        else:
            docs = col.stream()
        return [HumanDecision.model_validate(d.to_dict()) for d in docs]

    def update_human_decision(self, decision: HumanDecision) -> bool:
        doc_ref = self.client.collection("continuum_decisions").document(decision.id)
        doc_ref.set(decision.model_dump(mode="json"))
        return True

    def save_dead_letter(self, source: str, payload: dict, error_message: str, is_retryable: bool) -> str:
        dl_id = f"dl_{uuid.uuid4().hex[:8]}"
        doc_ref = self.client.collection("continuum_dead_letters").document(dl_id)
        doc_ref.set({
            "id": dl_id,
            "source": source,
            "payload": payload,
            "error_message": error_message,
            "is_retryable": is_retryable,
            "created_at": datetime.now(timezone.utc).isoformat(),
        })
        return dl_id

    def list_dead_letters(self) -> list[dict]:
        docs = self.client.collection("continuum_dead_letters").stream()
        return [d.to_dict() for d in docs]


def compute_event_hash(source_id: str, message_text: str) -> str:
    """Compute SHA256 idempotency hash for an incoming signal."""
    raw = f"{source_id}:{message_text.strip()}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()
