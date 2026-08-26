"""Clean up duplicate travel buffers from Google Calendar."""

import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src")))

from continuum.credentials import ProductionCredentialLoader
from continuum.actuators.calendar import GoogleCalendarAPIAdapter


def cleanup_buffers():
    loader = ProductionCredentialLoader(token_file="token.json")
    creds = loader.load_credentials()
    adapter = GoogleCalendarAPIAdapter(calendar_id="primary", credentials=creds)

    print("Cleaning up duplicate Continuum travel buffers on Google Calendar...")
    res = adapter.service.events().list(
        calendarId="primary",
        q="[Continuum] Travel",
        maxResults=20,
    ).execute()

    items = res.get("items", [])
    pre_buffers = [it for it in items if "to Appointment" in it.get("summary", "")]
    post_buffers = [it for it in items if "from Appointment" in it.get("summary", "")]

    print(f"Found {len(pre_buffers)} 'Travel to' buffers and {len(post_buffers)} 'Travel from' buffers.")

    # Keep the most recently updated one for each and delete extras
    if len(pre_buffers) > 1:
        # Sort by updated desc
        pre_buffers.sort(key=lambda x: x.get("updated", ""), reverse=True)
        for extra in pre_buffers[1:]:
            eid = extra["id"]
            print(f"Deleting stale duplicate pre-buffer: {eid} ({extra.get('summary')})")
            adapter.service.events().delete(calendarId="primary", eventId=eid).execute()

    if len(post_buffers) > 1:
        post_buffers.sort(key=lambda x: x.get("updated", ""), reverse=True)
        for extra in post_buffers[1:]:
            eid = extra["id"]
            print(f"Deleting stale duplicate post-buffer: {eid} ({extra.get('summary')})")
            adapter.service.events().delete(calendarId="primary", eventId=eid).execute()

    print("Cleanup complete! Only unique active travel buffers remain.")


if __name__ == "__main__":
    cleanup_buffers()
