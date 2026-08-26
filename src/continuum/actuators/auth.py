"""OAuth2 Authentication helper for Google Calendar and Gmail."""

import os
from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request
from google_auth_oauthlib.flow import InstalledAppFlow
from continuum.credentials import REQUIRED_SCOPES, CALENDAR_EVENTS_SCOPE, GMAIL_READONLY_SCOPE

SCOPES = REQUIRED_SCOPES


def get_user_credentials(
    credentials_file: str = "credentials.json",
    token_file: str = "token.json",
) -> Credentials:
    """Authenticate via browser OAuth2 flow and persist token.json."""
    creds = None

    if os.path.exists(token_file):
        try:
            creds = Credentials.from_authorized_user_file(token_file, SCOPES)
        except Exception:
            creds = None

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            if not os.path.exists(credentials_file):
                raise FileNotFoundError(
                    f"OAuth credentials file '{credentials_file}' not found.\n"
                    "Please download your OAuth Desktop Client JSON from Google Cloud Console "
                    f"and save it as '{credentials_file}'."
                )
            flow = InstalledAppFlow.from_client_secrets_file(credentials_file, SCOPES)
            creds = flow.run_local_server(port=0)

        # Save token for subsequent runs
        with open(token_file, "w", encoding="utf-8") as token:
            token.write(creds.to_json())

    return creds


if __name__ == "__main__":
    print("Starting Google Calendar & Gmail sign-in...")
    try:
        credentials = get_user_credentials()
        print("SUCCESS! Google authentication verified and token.json saved.")
    except Exception as e:
        print(f"Error: {e}")
