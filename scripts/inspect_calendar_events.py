"""Diagnostic tool to inspect all events on Google Calendar for today."""

import os
import sys
from datetime import datetime, timezone, timedelta

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src")))

from continuum.credentials import ProductionCredentialLoader
from continuum.actuators.calendar import GoogleCalendarAPIAdapter


def inspect_calendar():
    loader = ProductionCredentialLoader(token_file="token.json")
    creds = loader.load_credentials()
    adapter = GoogleCalendarAPIAdapter(calendar_id="primary", credentials=creds)

    now = datetime.now(timezone.utc)
    start_of_day = datetime(now.year, now.month, now.day, 0, 0, 0, tzinfo=timezone.utc)
    end_of_day = start_of_day + timedelta(days=1)

    print("=" * 76)
    print(f"GOOGLE CALENDAR EVENTS FOR TODAY ({start_of_day.date()}):")
    print("=" * 76)

    res = adapter.service.events().list(
        calendarId="primary",
        timeMin=start_of_day.isoformat(),
        timeMax=end_of_day.isoformat(),
        singleEvents=True,
        orderBy="startTime",
    ).execute()

    items = res.get("items", [])
    if not items:
        print("No events found for today.")
        return

    for idx, item in enumerate(items, 1):
        eid = item.get("id")
        summary = item.get("summary", "(No title)")
        start = item.get("start", {}).get("dateTime") or item.get("start", {}).get("date")
        end = item.get("end", {}).get("dateTime") or item.get("end", {}).get("date")
        created = item.get("created")
        updated = item.get("updated")
        source = item.get("source", {}).get("title") or item.get("creator", {}).get("email")
        ext_props = item.get("extendedProperties", {}).get("private", {})

        print(f"\n[{idx}] {summary}")
        print(f"    Event ID:   {eid}")
        print(f"    Start:      {start}")
        print(f"    End:        {end}")
        print(f"    Created:    {created}")
        print(f"    Updated:    {updated}")
        print(f"    Source:     {source}")
        print(f"    Continuum:  {ext_props.get('continuum_managed', 'false')}")

    print("\n" + "=" * 76)


if __name__ == "__main__":
    inspect_calendar()
