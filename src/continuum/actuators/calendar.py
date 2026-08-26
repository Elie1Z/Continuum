"""Google Calendar actuator with real API support and deterministic in-memory adapter."""

import os
import logging
from datetime import datetime, timezone
from typing import Any
from continuum.models.schemas import CalendarEvent
from continuum.credentials import ProductionCredentialLoader, CALENDAR_EVENTS_SCOPE

logger = logging.getLogger(__name__)


class CalendarAdapter:
    """Base interface for Calendar operations."""

    def get_event(self, event_id: str) -> CalendarEvent | None:
        raise NotImplementedError

    def list_events(self, time_min: datetime, time_max: datetime) -> list[CalendarEvent]:
        raise NotImplementedError

    def update_event_time(self, event_id: str, new_start: datetime, new_end: datetime) -> bool:
        raise NotImplementedError

    def create_or_update_buffers(
        self,
        commitment_id: str,
        pre_window: tuple[datetime, datetime],
        post_window: tuple[datetime, datetime],
    ) -> list[str]:
        raise NotImplementedError


class InMemoryCalendarAdapter(CalendarAdapter):
    """In-memory calendar adapter for deterministic testing and local execution."""

    def __init__(self, initial_events: list[CalendarEvent] | None = None):
        self.events: dict[str, CalendarEvent] = {}
        self.simulate_write_failure: bool = False
        self.simulate_read_back_corrupt: bool = False

        if initial_events:
            for e in initial_events:
                self.events[e.id] = e

    def get_event(self, event_id: str) -> CalendarEvent | None:
        event = self.events.get(event_id)
        if not event:
            return None
        if self.simulate_read_back_corrupt:
            from datetime import timedelta
            return CalendarEvent(
                id=event.id,
                summary=event.summary,
                start_time=event.start_time + timedelta(hours=1),
                end_time=event.end_time + timedelta(hours=1),
                is_solo_flexible=event.is_solo_flexible,
                attendees_count=event.attendees_count,
                is_continuum_managed=event.is_continuum_managed,
            )
        return event

    def list_events(self, time_min: datetime, time_max: datetime) -> list[CalendarEvent]:
        return list(self.events.values())

    def update_event_time(self, event_id: str, new_start: datetime, new_end: datetime) -> bool:
        if self.simulate_write_failure:
            return False
        if event_id not in self.events:
            return False
        ev = self.events[event_id]
        self.events[event_id] = CalendarEvent(
            id=ev.id,
            summary=ev.summary,
            start_time=new_start,
            end_time=new_end,
            is_solo_flexible=ev.is_solo_flexible,
            attendees_count=ev.attendees_count,
            is_continuum_managed=True,
            metadata={**ev.metadata, "continuum_managed": "true"},
        )
        return True

    def create_or_update_buffers(
        self,
        commitment_id: str,
        pre_window: tuple[datetime, datetime],
        post_window: tuple[datetime, datetime],
    ) -> list[str]:
        pre_id = f"buf_pre_{commitment_id}"
        post_id = f"buf_post_{commitment_id}"

        self.events[pre_id] = CalendarEvent(
            id=pre_id,
            summary="[Continuum] Travel to Appointment",
            start_time=pre_window[0],
            end_time=pre_window[1],
            is_solo_flexible=True,
            attendees_count=1,
            is_continuum_managed=True,
        )

        self.events[post_id] = CalendarEvent(
            id=post_id,
            summary="[Continuum] Travel from Appointment",
            start_time=post_window[0],
            end_time=post_window[1],
            is_solo_flexible=True,
            attendees_count=1,
            is_continuum_managed=True,
        )
        return [pre_id, post_id]


class GoogleCalendarAPIAdapter(CalendarAdapter):
    """Live Google Calendar REST API v3 adapter supporting both OAuth2 user tokens and Service Accounts."""

    def __init__(
        self,
        calendar_id: str = "primary",
        credentials: Any | None = None,
        token_file: str | None = None,
    ):
        self.calendar_id = calendar_id
        self.service = None

        creds = credentials
        if not creds:
            try:
                tf = token_file or os.environ.get("GOOGLE_CALENDAR_TOKEN_FILE", "token.json")
                loader = ProductionCredentialLoader(token_file=tf)
                creds = loader.load_credentials()
            except Exception as e:
                logger.debug(f"GoogleCalendarAPIAdapter: credentials not loaded at init: {e}")
                creds = None

        if creds:
            from googleapiclient.discovery import build
            self.service = build("calendar", "v3", credentials=creds)

    def get_event(self, event_id: str) -> CalendarEvent | None:
        if not self.service:
            return None
        try:
            item = self.service.events().get(calendarId=self.calendar_id, eventId=event_id).execute()
            start_str = item["start"].get("dateTime", item["start"].get("date"))
            end_str = item["end"].get("dateTime", item["end"].get("date"))
            return CalendarEvent(
                id=item["id"],
                summary=item.get("summary", ""),
                start_time=datetime.fromisoformat(start_str.replace("Z", "+00:00")),
                end_time=datetime.fromisoformat(end_str.replace("Z", "+00:00")),
                attendees_count=len(item.get("attendees", [])) or 1,
                is_continuum_managed=item.get("extendedProperties", {}).get("private", {}).get("continuum_managed") == "true",
            )
        except Exception as e:
            logger.warning(f"Error fetching calendar event '{event_id}': {e}")
            return None

    def list_events(self, time_min: datetime, time_max: datetime) -> list[CalendarEvent]:
        if not self.service:
            return []
        try:
            res = self.service.events().list(
                calendarId=self.calendar_id,
                timeMin=time_min.isoformat(),
                timeMax=time_max.isoformat(),
                singleEvents=True,
                orderBy="startTime",
            ).execute()
            events = []
            for item in res.get("items", []):
                start_str = item["start"].get("dateTime", item["start"].get("date"))
                end_str = item["end"].get("dateTime", item["end"].get("date"))
                events.append(
                    CalendarEvent(
                        id=item["id"],
                        summary=item.get("summary", ""),
                        start_time=datetime.fromisoformat(start_str.replace("Z", "+00:00")),
                        end_time=datetime.fromisoformat(end_str.replace("Z", "+00:00")),
                        attendees_count=len(item.get("attendees", [])) or 1,
                        is_continuum_managed=item.get("extendedProperties", {}).get("private", {}).get("continuum_managed") == "true",
                    )
                )
            return events
        except Exception as e:
            logger.warning(f"Error listing calendar events: {e}")
            return []

    def update_event_time(self, event_id: str, new_start: datetime, new_end: datetime) -> bool:
        if not self.service:
            return False
        try:
            body = {
                "start": {"dateTime": new_start.isoformat()},
                "end": {"dateTime": new_end.isoformat()},
                "extendedProperties": {
                    "private": {
                        "continuum_managed": "true",
                    }
                }
            }
            self.service.events().patch(calendarId=self.calendar_id, eventId=event_id, body=body).execute()
            return True
        except Exception as e:
            logger.error(f"Error updating calendar event '{event_id}': {e}")
            return False

    def create_or_update_buffers(
        self,
        commitment_id: str,
        pre_window: tuple[datetime, datetime],
        post_window: tuple[datetime, datetime],
    ) -> list[str]:
        """Idempotently update existing travel buffers or insert if none exist, cleaning duplicates."""
        if not self.service:
            return []
        result_ids = []
        try:
            # Query existing Continuum travel buffers
            all_items = self.service.events().list(
                calendarId=self.calendar_id,
                q="[Continuum] Travel",
                maxResults=20,
            ).execute().get("items", [])

            existing_pre = [it for it in all_items if "to Appointment" in it.get("summary", "")]
            existing_post = [it for it in all_items if "from Appointment" in it.get("summary", "")]

            # Update or create pre-buffer
            if existing_pre:
                pre_id = existing_pre[0]["id"]
                self.service.events().patch(
                    calendarId=self.calendar_id,
                    eventId=pre_id,
                    body={
                        "summary": "[Continuum] Travel to Appointment",
                        "start": {"dateTime": pre_window[0].isoformat()},
                        "end": {"dateTime": pre_window[1].isoformat()},
                    },
                ).execute()
                result_ids.append(pre_id)
                # Clean up any duplicate pre-buffers
                for extra in existing_pre[1:]:
                    try:
                        self.service.events().delete(calendarId=self.calendar_id, eventId=extra["id"]).execute()
                    except Exception:
                        pass
            else:
                pre_body = {
                    "summary": "[Continuum] Travel to Appointment",
                    "start": {"dateTime": pre_window[0].isoformat()},
                    "end": {"dateTime": pre_window[1].isoformat()},
                    "extendedProperties": {"private": {"continuum_managed": "true", "commitment_id": commitment_id}}
                }
                pre_ev = self.service.events().insert(calendarId=self.calendar_id, body=pre_body).execute()
                result_ids.append(pre_ev["id"])

            # Update or create post-buffer
            if existing_post:
                post_id = existing_post[0]["id"]
                self.service.events().patch(
                    calendarId=self.calendar_id,
                    eventId=post_id,
                    body={
                        "summary": "[Continuum] Travel from Appointment",
                        "start": {"dateTime": post_window[0].isoformat()},
                        "end": {"dateTime": post_window[1].isoformat()},
                    },
                ).execute()
                result_ids.append(post_id)
                # Clean up any duplicate post-buffers
                for extra in existing_post[1:]:
                    try:
                        self.service.events().delete(calendarId=self.calendar_id, eventId=extra["id"]).execute()
                    except Exception:
                        pass
            else:
                post_body = {
                    "summary": "[Continuum] Travel from Appointment",
                    "start": {"dateTime": post_window[0].isoformat()},
                    "end": {"dateTime": post_window[1].isoformat()},
                    "extendedProperties": {"private": {"continuum_managed": "true", "commitment_id": commitment_id}}
                }
                post_ev = self.service.events().insert(calendarId=self.calendar_id, body=post_body).execute()
                result_ids.append(post_ev["id"])

        except Exception as e:
            logger.warning(f"Failed to create or update travel buffers in live Google Calendar: {e}")

        return result_ids
