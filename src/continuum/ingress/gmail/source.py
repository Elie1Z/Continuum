"""Gmail Event Source: processes Pub/Sub notifications, queries history, and feeds the unified boundary."""

import base64
import json
import uuid
import logging
from typing import Any
from continuum.pipeline import ReconciliationPipeline
from continuum.ingress.events import NormalizedEvent
from continuum.ingress.gmail.client import GmailClientInterface
from continuum.ingress.gmail.checkpoint import GmailHistoryCheckpointManager
from continuum.ingress.gmail.mime import parse_gmail_message
from continuum.storage.repository import compute_event_hash
from continuum.telemetry import (
    log_pubsub_received,
    log_gmail_history_poll_detected,
    log_gmail_history_fetched,
    log_gmail_message_fetched,
    log_event_normalized,
)

logger = logging.getLogger(__name__)


class GmailEventSource:
    """Processes Google Cloud Pub/Sub Gmail push notifications and bridges them into Continuum with retry classification."""

    def __init__(
        self,
        pipeline: ReconciliationPipeline,
        gmail_client: GmailClientInterface,
        checkpoint_manager: GmailHistoryCheckpointManager | None = None,
    ):
        self.pipeline = pipeline
        self.gmail_client = gmail_client
        self.checkpoint_manager = checkpoint_manager or GmailHistoryCheckpointManager(pipeline.repository)

    def handle_pubsub_push(self, pubsub_payload: dict[str, Any], reconciliation_id: str | None = None) -> dict[str, Any]:
        """Handle incoming Google Cloud Pub/Sub push notification with retry classification and dead-lettering."""
        recon_id = reconciliation_id or f"recon_{uuid.uuid4().hex[:10]}"
        message_wrapper = pubsub_payload.get("message")
        if not message_wrapper or not isinstance(message_wrapper, dict):
            self.pipeline.repository.save_dead_letter(
                source="pubsub",
                payload=pubsub_payload,
                error_message="Missing 'message' field in Pub/Sub body",
                is_retryable=False,
            )
            return {
                "success": False,
                "status": "INVALID_PUBSUB_PAYLOAD",
                "reconciliation_id": recon_id,
                "is_retryable": False,
                "error": "Missing 'message' field in Pub/Sub body",
            }

        pubsub_msg_id = message_wrapper.get("messageId", "")
        raw_data = message_wrapper.get("data", "")

        # 1. Idempotency Check on Pub/Sub Message ID
        if pubsub_msg_id:
            dedup_key = f"pubsub_{pubsub_msg_id}"
            if self.pipeline.repository.is_event_processed(dedup_key):
                return {
                    "success": False,
                    "status": "DUPLICATE_PUBSUB_IGNORED",
                    "reconciliation_id": recon_id,
                    "is_retryable": False,
                    "pubsub_message_id": pubsub_msg_id,
                }

        # 2. Base64 Decode Notification Data
        try:
            decoded_bytes = base64.b64decode(raw_data)
            notification = json.loads(decoded_bytes.decode("utf-8"))
        except Exception as e:
            self.pipeline.repository.save_dead_letter(
                source="pubsub",
                payload=pubsub_payload,
                error_message=f"Failed to decode Pub/Sub data: {str(e)}",
                is_retryable=False,
            )
            return {
                "success": False,
                "status": "INVALID_NOTIFICATION_DATA",
                "reconciliation_id": recon_id,
                "is_retryable": False,
                "error": f"Failed to decode Pub/Sub data: {str(e)}",
            }

        email_address = notification.get("emailAddress")
        new_history_id = notification.get("historyId")

        if not email_address or not new_history_id:
            self.pipeline.repository.save_dead_letter(
                source="pubsub",
                payload=notification,
                error_message="Missing emailAddress or historyId in notification",
                is_retryable=False,
            )
            return {
                "success": False,
                "status": "INVALID_NOTIFICATION_SCHEMA",
                "reconciliation_id": recon_id,
                "is_retryable": False,
                "error": "Missing emailAddress or historyId in notification",
            }

        if pubsub_msg_id and not pubsub_msg_id.startswith("daemon_"):
            log_pubsub_received(pubsub_msg_id, email_address, str(new_history_id), reconciliation_id=recon_id)
        else:
            log_gmail_history_poll_detected(email_address, str(new_history_id), reconciliation_id=recon_id)
        self.checkpoint_manager.record_notification_processed(email_address)

        # 3. Checkpoint Evaluation
        last_history_id = self.checkpoint_manager.get_last_history_id(email_address)

        if not last_history_id:
            # Baseline initialization: store initial checkpoint and do NOT trigger retroactive mutations
            self.checkpoint_manager.save_checkpoint(email_address, str(new_history_id))
            if pubsub_msg_id:
                self.pipeline.repository.mark_event_processed(f"pubsub_{pubsub_msg_id}")
            return {
                "success": True,
                "status": "BASELINE_INITIALIZED",
                "reconciliation_id": recon_id,
                "is_retryable": False,
                "email": email_address,
                "history_id": str(new_history_id),
            }

        if int(new_history_id) <= int(last_history_id):
            if pubsub_msg_id:
                self.pipeline.repository.mark_event_processed(f"pubsub_{pubsub_msg_id}")
            return {
                "success": True,
                "status": "NO_NEW_HISTORY",
                "reconciliation_id": recon_id,
                "is_retryable": False,
                "last_history_id": last_history_id,
                "current_history_id": str(new_history_id),
            }

        # 4. Fetch Incremental History
        try:
            history_records = self.gmail_client.list_history(
                start_history_id=last_history_id,
                label_id="INBOX",
            )
            log_gmail_history_fetched(str(new_history_id), len(history_records), reconciliation_id=recon_id)
        except Exception as e:
            err_str = str(e).lower()
            if "404" in err_str or "expired" in err_str:
                # History expired recovery path: safe baseline resync without speculative calendar mutations
                recovery = self.checkpoint_manager.handle_expired_checkpoint(email_address, str(new_history_id))
                if pubsub_msg_id:
                    self.pipeline.repository.mark_event_processed(f"pubsub_{pubsub_msg_id}")
                return {
                    "success": False,
                    "status": "HISTORY_EXPIRED_RESYNCHRONIZED",
                    "reconciliation_id": recon_id,
                    "is_retryable": False,
                    "recovery": recovery,
                }

            # Classify temporary vs permanent API error
            is_retryable = any(code in err_str for code in ["429", "500", "503", "timeout", "unavailable", "connection"])
            if not is_retryable:
                self.pipeline.repository.save_dead_letter(
                    source="gmail_history",
                    payload={"email": email_address, "history_id": new_history_id},
                    error_message=str(e),
                    is_retryable=False,
                )

            return {
                "success": False,
                "status": "GMAIL_API_FAILURE",
                "reconciliation_id": recon_id,
                "is_retryable": is_retryable,
                "error": f"Failed to list history: {str(e)}",
            }

        # 5. Process Discovered Messages
        discovered_message_ids: list[str] = []
        for record in history_records:
            for added in record.get("messagesAdded", []):
                msg = added.get("message", {})
                mid = msg.get("id")
                if mid and mid not in discovered_message_ids:
                    discovered_message_ids.append(mid)

        reconciliation_results: list[dict[str, Any]] = []

        for msg_id in discovered_message_ids:
            try:
                msg_data = self.gmail_client.get_message(msg_id)
                normalized_event = parse_gmail_message(msg_data)
                log_gmail_message_fetched(msg_id, msg_data.get("threadId"), normalized_event.sender, reconciliation_id=recon_id)
                log_event_normalized(msg_id, "gmail", reconciliation_id=recon_id)

                # Lightweight filtering: check if email looks schedule-related
                if not self._is_schedule_candidate(normalized_event):
                    reconciliation_results.append({
                        "message_id": msg_id,
                        "status": "FILTERED_NON_SCHEDULE_EMAIL",
                    })
                    continue

                # Ingest through the exact same Continuum pipeline boundary
                res = self.pipeline.process_normalized_event(
                    normalized_event,
                    reconciliation_id=recon_id,
                )
                reconciliation_results.append({
                    "message_id": msg_id,
                    "reconciliation": res,
                })
            except Exception as e:
                logger.error(f"Error processing message {msg_id}: {e}")
                reconciliation_results.append({
                    "message_id": msg_id,
                    "status": "MESSAGE_PROCESSING_ERROR",
                    "error": str(e),
                })

        # 6. Advance Checkpoint & Mark Pub/Sub Processed
        self.checkpoint_manager.advance_checkpoint(email_address, str(new_history_id))
        if pubsub_msg_id:
            self.pipeline.repository.mark_event_processed(f"pubsub_{pubsub_msg_id}")

        # Evaluate overall batch success
        batch_success = True
        batch_status = "PROCESSED"
        is_retryable = False

        for r in reconciliation_results:
            recon = r.get("reconciliation")
            if recon and not recon.get("success"):
                batch_success = False
                batch_status = recon.get("status", "PROCESSING_FAILED")
                if recon.get("is_retryable"):
                    is_retryable = True
            elif r.get("status") == "MESSAGE_PROCESSING_ERROR":
                batch_success = False
                batch_status = "PROCESSING_FAILED"

        return {
            "success": batch_success,
            "status": batch_status,
            "reconciliation_id": recon_id,
            "is_retryable": is_retryable,
            "email": email_address,
            "previous_history_id": last_history_id,
            "new_history_id": str(new_history_id),
            "messages_found": len(discovered_message_ids),
            "results": reconciliation_results,
        }

    def _is_schedule_candidate(self, event: NormalizedEvent) -> bool:
        """Lightweight relevance check to avoid running LLM on promotional/spam emails."""
        text = f"{event.subject} {event.body}".lower()
        keywords = [
            "appointment", "reschedule", "rescheduled", "meeting",
            "moved", "dr.", "doctor", "clinic", "exam", "visit",
            "schedule", "time", "pm", "am", "calendar"
        ]
        return any(kw in text for kw in keywords)
