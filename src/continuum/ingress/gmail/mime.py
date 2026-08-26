"""MIME message parsing and extraction for Gmail messages."""

import base64
import html
import re
from datetime import datetime, timezone
from typing import Any
from continuum.ingress.events import NormalizedEvent


def decode_base64url(data_str: str) -> str:
    """Decode a base64url-encoded string from Gmail API."""
    if not data_str:
        return ""
    # Add padding if needed
    padded = data_str + "=" * ((4 - len(data_str) % 4) % 4)
    raw_bytes = base64.urlsafe_b64decode(padded)
    return raw_bytes.decode("utf-8", errors="replace")


def strip_html_tags(html_content: str) -> str:
    """Strip HTML tags and unescape HTML entities to get clean plain text."""
    # Replace block/break tags with newlines
    text = re.sub(r"<(?:p|br|div|tr|h\d)[^>]*>", "\n", html_content, flags=re.IGNORECASE)
    # Strip remaining tags
    text = re.sub(r"<[^>]+>", "", text)
    # Unescape HTML entities (e.g. &amp;, &#39;)
    text = html.unescape(text)
    # Collapse excess whitespace
    lines = [line.strip() for line in text.splitlines()]
    return "\n".join(line for line in lines if line)


def extract_body_from_payload(payload: dict[str, Any]) -> str:
    """Extract plain text body from Gmail message payload, falling back to HTML."""
    mime_type = payload.get("mimeType", "")

    # Direct single-part text/plain
    if mime_type == "text/plain" and "data" in payload.get("body", {}):
        return decode_base64url(payload["body"]["data"])

    # Search multipart
    parts = payload.get("parts", [])
    plain_text = ""
    html_text = ""

    for part in parts:
        part_mime = part.get("mimeType", "")
        if part_mime == "text/plain" and "data" in part.get("body", {}):
            plain_text = decode_base64url(part["body"]["data"])
            break
        elif part_mime == "text/html" and "data" in part.get("body", {}):
            html_text = decode_base64url(part["body"]["data"])
        elif "parts" in part:
            # Nested multipart
            nested_body = extract_body_from_payload(part)
            if nested_body:
                return nested_body

    if plain_text:
        return plain_text.strip()
    if html_text:
        return strip_html_tags(html_text)

    # Fallback to direct body data if present
    if "data" in payload.get("body", {}):
        decoded = decode_base64url(payload["body"]["data"])
        return strip_html_tags(decoded) if "<" in decoded else decoded.strip()

    return ""


def parse_gmail_message(message_data: dict[str, Any]) -> NormalizedEvent:
    """Parse a full Gmail message dictionary into a NormalizedEvent."""
    msg_id = message_data.get("id", "msg_unknown")
    payload = message_data.get("payload", {})
    headers_list = payload.get("headers", [])

    headers: dict[str, str] = {}
    for h in headers_list:
        headers[h.get("name", "").lower()] = h.get("value", "")

    sender = headers.get("from", "Unknown Sender")
    subject = headers.get("subject", "")
    body = extract_body_from_payload(payload)

    # If body is still empty, fall back to snippet
    if not body:
        body = message_data.get("snippet", "")

    # Parse date or use now
    received_at = datetime.now(timezone.utc)
    if "internalDate" in message_data:
        try:
            ts_ms = int(message_data["internalDate"])
            received_at = datetime.fromtimestamp(ts_ms / 1000.0, tz=timezone.utc)
        except (ValueError, TypeError):
            pass

    return NormalizedEvent(
        source="gmail",
        source_event_id=msg_id,
        received_at=received_at,
        sender=sender,
        subject=subject,
        body=body,
        raw_headers=headers,
        metadata={
            "thread_id": message_data.get("threadId"),
            "history_id": message_data.get("historyId"),
            "label_ids": message_data.get("labelIds", []),
        },
    )
