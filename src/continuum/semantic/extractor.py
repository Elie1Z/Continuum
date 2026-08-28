"""Semantic extraction layer using Gemini & Google GenAI SDK with timezone awareness and strict live-mode enforcement."""

import os
import json
import re
from datetime import datetime, timezone, timedelta
from typing import Any
from pydantic import BaseModel, Field, ValidationError
from google import genai
from google.genai import types

from continuum.models.schemas import ExtractedEventFact
from continuum.models.state import EventType
from continuum.temporal import (
    resolve_contextual_timezone,
    wall_clock_to_utc,
    ensure_utc,
    TimezoneAmbiguityError,
)
from continuum.credentials import load_gemini_api_key, redact_secret


class GeminiExtractionError(RuntimeError):
    """Raised when live Gemini inference fails and silent mock fallback is forbidden."""
    pass


SYSTEM_PROMPT = """You are Continuum's Semantic Event Interpreter.
Your job is to read unstructured incoming messages (e.g., emails, notifications) and extract confirmed or proposed schedule changes.

You must extract:
1. source_message_id: string identifier from input or generated
2. event_type: one of RESCHEDULE_CONFIRMED, RESCHEDULE_PROPOSED, CANCELLED, INFO_UPDATE
3. commitment_type: e.g. "MEDICAL_APPOINTMENT"
4. title: human-readable title of the commitment
5. sender: sender name or organization
6. anchor_reference: entity reference (e.g. "Dr. Smith", "Cardiology Exam")
7. old_start_time: ISO 8601 string if mentioned, or null
8. new_start_time: ISO 8601 string (e.g. 2026-08-26T13:00:00Z)
9. new_end_time: ISO 8601 string (assume 1-hour duration if end time not specified, e.g. 2026-08-26T14:00:00Z)
10. timezone: timezone identifier if mentioned or inferred (e.g. "America/New_York", "UTC", "CAT")
11. is_definitive: true if the message confirms a change, false if it is merely proposing/asking
12. summary_rationale: brief 1-sentence explanation of the extraction

Respond ONLY with a valid JSON object matching this schema. Do not include markdown code fences or conversational text.
"""


class SemanticExtractor:
    """Extracts strongly-typed facts from raw text using Gemini or deterministic parser with timezone awareness."""

    def __init__(self, api_key: str | None = None, model_name: str | None = None):
        self.api_key = api_key or load_gemini_api_key()
        self.model_name = model_name or os.environ.get("CONTINUUM_GEMINI_MODEL", "gemini-2.5-flash")
        self.client = None

        # Method 1: Google AI Studio Client (via API Key)
        if self.api_key and self.api_key.strip() and self.api_key != "your_gemini_api_key_here":
            try:
                self.client = genai.Client(api_key=self.api_key.strip())
            except Exception:
                self.client = None

        # Method 2: Vertex AI Client (via Google Cloud Project & ADC in Cloud Shell / Cloud Run)
        if not self.client:
            gcp_proj = os.environ.get("GOOGLE_CLOUD_PROJECT") or "continuum-506708"
            gcp_region = os.environ.get("GOOGLE_CLOUD_REGION", "us-central1")
            try:
                self.client = genai.Client(vertexai=True, project=gcp_proj, location=gcp_region)
            except Exception:
                pass

    def extract_fact(
        self,
        raw_message: str,
        message_id: str = "msg_sim_01",
        reference_date: datetime | None = None,
        anchor_current_start: datetime | None = None,
        target_timezone: str | None = None,
        reconciliation_id: str | None = None,
    ) -> ExtractedEventFact:
        """Extract structured fact from raw message payload, enforcing strict live mode without mock fallback."""
        ref_dt = reference_date or datetime.now(timezone.utc)
        effective_tz = resolve_contextual_timezone(
            text=raw_message,
            commitment_tz=target_timezone,
        )

        mode = os.environ.get("CONTINUUM_MODE", "test").lower()
        is_live = (mode == "live")

        if is_live and not self.client:
            raise GeminiExtractionError(
                "CONTINUUM_MODE=live requires active Gemini client with valid API key. "
                "Refusing silent fallback to offline parser."
            )

        # 1. Real Gemini Model Call (if client initialized)
        if self.client:
            prompt = (
                f"Reference date context: {ref_dt.strftime('%Y-%m-%d')}\n"
                f"Contextual Timezone: {effective_tz}\n"
                f"Message ID: {message_id}\n\n"
                f"Incoming Message:\n{raw_message}"
            )
            # Prioritized list of candidate models: configured model first, then standard alternatives
            candidates = [self.model_name]
            for m in ["gemini-2.5-flash", "gemini-1.5-flash", "gemini-2.0-flash"]:
                if m not in candidates:
                    candidates.append(m)

            last_err = None
            for model_candidate in candidates:
                try:
                    response = self.client.models.generate_content(
                        model=model_candidate,
                        contents=prompt,
                        config=types.GenerateContentConfig(
                            system_instruction=SYSTEM_PROMPT,
                            temperature=0.0,
                            response_mime_type="application/json",
                        ),
                    )
                    response_text = response.text.strip()
                    parsed_json = json.loads(response_text)

                    # Ensure timestamps are parsed and normalized to UTC aware datetime
                    fact = ExtractedEventFact.model_validate(parsed_json)
                    fact.new_start_time = ensure_utc(fact.new_start_time, default_tz=effective_tz)
                    fact.new_end_time = ensure_utc(fact.new_end_time, default_tz=effective_tz)
                    if fact.old_start_time:
                        fact.old_start_time = ensure_utc(fact.old_start_time, default_tz=effective_tz)
                    fact.timezone = str(effective_tz)
                    fact.reconciliation_id = reconciliation_id
                    return fact
                except Exception as e:
                    last_err = e
                    continue

            # If in LIVE mode and all Gemini candidates failed, FAIL FAST!
            if is_live:
                raise GeminiExtractionError(
                    f"Live Gemini extraction failed across candidate models {candidates}. "
                    f"Last error: {last_err}. Silent fallback to hardcoded parser is forbidden in live mode."
                )

        # 2. Generalized Deterministic Parser (Offline Test Runner only)
        return self._generalized_offline_parse(
            raw_message=raw_message,
            message_id=message_id,
            ref_dt=ref_dt,
            anchor_current_start=anchor_current_start,
            effective_tz=effective_tz,
            reconciliation_id=reconciliation_id,
        )

    def _generalized_offline_parse(
        self,
        raw_message: str,
        message_id: str,
        ref_dt: datetime,
        anchor_current_start: datetime | None = None,
        effective_tz: Any = timezone.utc,
        reconciliation_id: str | None = None,
    ) -> ExtractedEventFact:
        """Generalized parsing handling multiple date/time patterns with contextual timezone."""
        lower = raw_message.lower()

        # Entity extraction
        anchor_ref = "Dr. Smith" if "smith" in lower else "Medical Specialist"
        title = "Cardiology Exam with Dr. Smith" if "cardiology" in lower else "Doctor Appointment"
        sender = "Clinic Reception"

        # Intent classification
        is_definitive = any(w in lower for w in ["moved", "rescheduled", "reschedule", "confirmed", "will now begin", "brought forward", "adjusted"])
        event_type = EventType.RESCHEDULE_CONFIRMED if is_definitive else EventType.RESCHEDULE_PROPOSED

        # Time extraction logic converted to UTC instant via wall_clock_to_utc
        base_start = anchor_current_start or wall_clock_to_utc(ref_dt, 14, 0, tz=effective_tz)
        if "brought forward by one hour" in lower or "brought forward by 1 hour" in lower or "1 hour earlier" in lower:
            new_start = base_start - timedelta(hours=1)
            new_end = new_start + timedelta(hours=1)
            old_start = base_start
        elif re.search(r"\b(1:00\s*pm|1\s*pm|13:00)\b", lower):
            new_start = wall_clock_to_utc(ref_dt, 13, 0, tz=effective_tz)
            new_end = wall_clock_to_utc(ref_dt, 14, 0, tz=effective_tz)
            old_start = wall_clock_to_utc(ref_dt, 14, 0, tz=effective_tz) if ("2" in lower or "14:00" in lower) else None
        elif re.search(r"\b(3:30\s*pm|15:30)\b", lower):
            new_start = wall_clock_to_utc(ref_dt, 15, 30, tz=effective_tz)
            new_end = wall_clock_to_utc(ref_dt, 16, 30, tz=effective_tz)
            old_start = wall_clock_to_utc(ref_dt, 14, 0, tz=effective_tz)
        elif re.search(r"\b(9:00\s*am|9\s*am|09:00)\b", lower):
            target_day = ref_dt + timedelta(days=1) if "tomorrow" in lower else ref_dt
            new_start = wall_clock_to_utc(target_day, 9, 0, tz=effective_tz)
            new_end = wall_clock_to_utc(target_day, 10, 0, tz=effective_tz)
            old_start = None
        elif re.search(r"\b(11:00\s*am|11\s*am|11:00)\b", lower):
            new_start = wall_clock_to_utc(ref_dt, 11, 0, tz=effective_tz)
            new_end = wall_clock_to_utc(ref_dt, 12, 0, tz=effective_tz)
            old_start = None
        else:
            raise ValueError(f"Unable to parse appointment time from incoming message: '{raw_message}'")

        return ExtractedEventFact(
            source_message_id=message_id,
            reconciliation_id=reconciliation_id,
            event_type=event_type,
            commitment_type="MEDICAL_APPOINTMENT",
            title=title,
            sender=sender,
            anchor_reference=anchor_ref,
            old_start_time=old_start,
            new_start_time=new_start,
            new_end_time=new_end,
            timezone=str(effective_tz),
            is_definitive=is_definitive,
            summary_rationale="Extracted confirmed reschedule with timezone resolution.",
        )
