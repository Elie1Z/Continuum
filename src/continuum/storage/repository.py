"""Persistence repository for commitments, requirements, deduplication, and audit ledger."""

import os
import json
import hashlib
import tempfile
import logging
from datetime import datetime, timezone
from continuum.models.schemas import Commitment, Requirement, AuditLedgerEntry

logger = logging.getLogger(__name__)


class StateRepository:
    """Interface for Continuum state and audit ledger persistence."""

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

    def get_audit_trail(self, intention_id: str | None = None) -> list[AuditLedgerEntry]:
        raise NotImplementedError

    def save_mailbox_checkpoint(self, email: str, last_history_id: str, watch_expiration: int | None = None) -> None:
        raise NotImplementedError

    def get_mailbox_checkpoint(self, email: str) -> dict | None:
        raise NotImplementedError


class InMemoryStateRepository(StateRepository):
    """In-memory implementation of StateRepository for testing and local execution."""

    def __init__(self):
        self.commitments: dict[str, Commitment] = {}
        self.requirements: dict[str, Requirement] = {}
        self.processed_hashes: set[str] = set()
        self.audit_ledger: list[AuditLedgerEntry] = []
        self.mailbox_checkpoints: dict[str, dict] = {}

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


class DurableJsonStateRepository(StateRepository):
    """Durable JSON-file backed repository surviving container and process restarts (for local test environments)."""

    def __init__(self, file_path: str = "continuum_state.json"):
        self.file_path = file_path
        self.commitments: dict[str, Commitment] = {}
        self.requirements: dict[str, Requirement] = {}
        self.processed_hashes: set[str] = set()
        self.audit_ledger: list[AuditLedgerEntry] = []
        self.mailbox_checkpoints: dict[str, dict] = {}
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
            "last_persisted": datetime.now(timezone.utc).isoformat(),
        }
        dir_name = os.path.dirname(os.path.abspath(self.file_path))
        os.makedirs(dir_name, exist_ok=True)
        # Write to temporary file in same directory for atomic rename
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


class FirestoreStateRepository(StateRepository):
    """Production managed Firestore repository for Cloud Run multi-instance persistence."""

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


def compute_event_hash(source_id: str, message_text: str) -> str:
    """Compute SHA256 idempotency hash for an incoming signal."""
    raw = f"{source_id}:{message_text.strip()}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()
