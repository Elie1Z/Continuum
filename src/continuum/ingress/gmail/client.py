"""Gmail API client adapter and deterministic mock for testing with draft creation support."""

import os
import uuid
import logging
from typing import Any
from continuum.credentials import ProductionCredentialLoader, GMAIL_READONLY_SCOPE

logger = logging.getLogger(__name__)


class GmailClientInterface:
    """Interface for interacting with Gmail API."""

    def watch_mailbox(self, topic_name: str, label_ids: list[str] = ["INBOX"]) -> dict[str, Any]:
        raise NotImplementedError

    def list_history(self, start_history_id: str, label_id: str = "INBOX") -> list[dict[str, Any]]:
        raise NotImplementedError

    def get_message(self, message_id: str) -> dict[str, Any]:
        raise NotImplementedError

    def create_draft(self, recipient: str, subject: str, body: str) -> dict[str, Any]:
        raise NotImplementedError


class MockGmailClient(GmailClientInterface):
    """Deterministic mock of Gmail API for testing push notifications, history, message retrieval, and drafts."""

    def __init__(self):
        self.messages: dict[str, dict[str, Any]] = {}
        self.history_records: list[dict[str, Any]] = []
        self.drafts: list[dict[str, Any]] = []
        self.current_history_id: int = 1000
        self.simulate_api_error: bool = False
        self.simulate_expired_history: bool = False

    def add_simulated_email(
        self,
        message_id: str,
        sender: str,
        subject: str,
        body_text: str,
        is_html: bool = False,
    ) -> int:
        """Helper for tests to inject a simulated email into the mock Gmail mailbox."""
        import base64
        self.current_history_id += 1
        new_hist_id = self.current_history_id

        # Encode body in base64url
        encoded_body = base64.urlsafe_b64encode(body_text.encode("utf-8")).decode("utf-8")
        mime_type = "text/html" if is_html else "text/plain"

        msg_obj = {
            "id": message_id,
            "threadId": f"thread_{message_id}",
            "labelIds": ["INBOX"],
            "historyId": str(new_hist_id),
            "payload": {
                "mimeType": mime_type,
                "headers": [
                    {"name": "From", "value": sender},
                    {"name": "Subject", "value": subject},
                    {"name": "Date", "value": "Wed, 26 Aug 2026 10:00:00 +0000"},
                ],
                "body": {
                    "data": encoded_body,
                    "size": len(body_text),
                },
            },
        }
        self.messages[message_id] = msg_obj

        # Add to history
        self.history_records.append({
            "id": str(new_hist_id),
            "messagesAdded": [{"message": {"id": message_id, "labelIds": ["INBOX"]}}],
        })
        return new_hist_id

    def watch_mailbox(self, topic_name: str, label_ids: list[str] = ["INBOX"]) -> dict[str, Any]:
        if self.simulate_api_error:
            raise RuntimeError("Gmail API watch error: 503 Service Unavailable")
        return {
            "historyId": str(self.current_history_id),
            "expiration": 1787800000000,
        }

    def list_history(self, start_history_id: str, label_id: str = "INBOX") -> list[dict[str, Any]]:
        if self.simulate_api_error:
            raise RuntimeError("Gmail API list_history error: 500 Internal Server Error")
        if self.simulate_expired_history:
            raise RuntimeError("404: Requested historyId is too old and expired.")

        start_num = int(start_history_id)
        results = [
            h for h in self.history_records
            if int(h["id"]) > start_num
        ]
        return results

    def get_message(self, message_id: str) -> dict[str, Any]:
        if self.simulate_api_error:
            raise RuntimeError(f"Gmail API get_message error: 503 Service Unavailable for {message_id}")
        if message_id not in self.messages:
            raise KeyError(f"Message {message_id} not found in mock mailbox")
        return self.messages[message_id]

    def create_draft(self, recipient: str, subject: str, body: str) -> dict[str, Any]:
        if self.simulate_api_error:
            raise RuntimeError("Gmail API create_draft error: 503 Service Unavailable")
        draft_id = f"draft_{len(self.drafts) + 1}"
        draft_obj = {
            "id": draft_id,
            "status": "DRAFT_CREATED",
            "message": {
                "id": f"msg_{draft_id}",
                "threadId": f"thread_{draft_id}",
                "recipient": recipient,
                "subject": subject,
                "body": body,
            },
        }
        self.drafts.append(draft_obj)
        return draft_obj


class LiveGmailClient(GmailClientInterface):
    """Live Google Gmail REST API v1 client."""

    def __init__(
        self,
        credentials: Any | None = None,
        token_file: str | None = None,
    ):
        self.service = None
        creds = credentials

        if not creds:
            try:
                tf = token_file or os.environ.get("GOOGLE_CALENDAR_TOKEN_FILE", "token.json")
                loader = ProductionCredentialLoader(token_file=tf)
                creds = loader.load_credentials()
            except Exception as e:
                logger.debug(f"LiveGmailClient: credentials not loaded at init: {e}")
                creds = None

        if creds:
            from googleapiclient.discovery import build
            self.service = build("gmail", "v1", credentials=creds)

    def watch_mailbox(self, topic_name: str, label_ids: list[str] = ["INBOX"]) -> dict[str, Any]:
        if not self.service:
            raise RuntimeError("Gmail client not authenticated. Please configure valid credentials.")
        body = {
            "topicName": topic_name,
            "labelIds": label_ids,
        }
        res = self.service.users().watch(userId="me", body=body).execute()
        return res

    def list_history(self, start_history_id: str, label_id: str = "INBOX") -> list[dict[str, Any]]:
        if not self.service:
            return []
        res = self.service.users().history().list(
            userId="me",
            startHistoryId=start_history_id,
            historyTypes=["messageAdded"],
            labelId=label_id,
        ).execute()
        return res.get("history", [])

    def get_message(self, message_id: str) -> dict[str, Any]:
        if not self.service:
            raise RuntimeError("Gmail client not authenticated.")
        return self.service.users().messages().get(
            userId="me",
            id=message_id,
            format="full",
        ).execute()

    def create_draft(self, recipient: str, subject: str, body: str) -> dict[str, Any]:
        """Create a real Gmail draft or prepare drafted action if compose scope is restricted."""
        import base64
        from email.mime.text import MIMEText

        if not self.service:
            raise RuntimeError("Gmail client not authenticated.")

        message = MIMEText(body)
        message["to"] = recipient
        message["subject"] = subject
        raw_message = base64.urlsafe_b64encode(message.as_bytes()).decode("utf-8")

        try:
            draft = self.service.users().drafts().create(
                userId="me",
                body={"message": {"raw": raw_message}},
            ).execute()
            return {
                "id": draft.get("id"),
                "status": "DRAFT_CREATED",
                "recipient": recipient,
                "subject": subject,
                "body": body,
            }
        except Exception as e:
            err_str = str(e).lower()
            if "insufficient" in err_str or "403" in err_str or "permission" in err_str:
                logger.warning(f"Gmail token lacks gmail.compose scope. Preparing draft in Continuum state: {e}")
                return {
                    "id": f"local_draft_{uuid.uuid4().hex[:8]}",
                    "status": "DRAFT_PREPARED_LOCAL",
                    "recipient": recipient,
                    "subject": subject,
                    "body": body,
                    "note": "Token has read-only scope; draft recorded in Continuum state.",
                }
            raise
