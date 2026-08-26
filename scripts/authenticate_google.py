"""Interactive CLI helper to authenticate user with Google Cloud OAuth2."""

import os
import sys
from continuum.credentials import REQUIRED_SCOPES
from scripts.cloudshell_authenticate import authenticate_headless


def run_auth():
    print("=" * 70)
    print("CONTINUUM GOOGLE AUTHENTICATION (Gmail + Calendar)")
    print("=" * 70)

    cred_file = "credentials.json"
    token_file = "token.json"

    if not os.path.exists(cred_file):
        print(f"\n[ERROR] '{cred_file}' was not found in the project root directory!")
        print("\nTo generate this file:")
        print("1. Go to Google Cloud Console: https://console.cloud.google.com/apis/credentials")
        print("2. Click '+ CREATE CREDENTIALS' -> 'OAuth client ID'")
        print("3. Application type: 'Desktop app' -> Name: 'Continuum Agent'")
        print("4. Click 'Create', then click 'DOWNLOAD JSON'")
        print(f"5. Save or rename the downloaded file as '{cred_file}' in: {os.path.abspath('.')}")
        print("\nOnce saved, run this script again:\n  python scripts/authenticate_google.py\n")
        sys.exit(1)

    # In Cloud Shell, remote SSH, or when running headless, use the URL copy-paste flow
    is_cloud_shell = "CLOUD_SHELL" in os.environ or "DEVSHELL_CLIENT_PORT" in os.environ
    force_headless = "--headless" in sys.argv or is_cloud_shell or os.environ.get("HEADLESS_AUTH") == "1"

    if force_headless or sys.platform != "win32":
        authenticate_headless(credentials_file=cred_file, token_file=token_file)
        return

    # Local desktop flow
    print(f"\nFound '{cred_file}'. Opening browser for OAuth authentication...")
    print("Scopes requested:")
    for s in REQUIRED_SCOPES:
        print(f"  - {s}")

    try:
        from continuum.actuators.auth import get_user_credentials
        creds = get_user_credentials(credentials_file=cred_file, token_file=token_file)
        print(f"\n[SUCCESS] Authentication verified!")
        print(f"Tokens successfully saved to '{os.path.abspath(token_file)}'.")
    except Exception as e:
        print(f"\n[INFO] Local browser server unavailable ({e}). Falling back to URL copy-paste mode...\n")
        authenticate_headless(credentials_file=cred_file, token_file=token_file)


if __name__ == "__main__":
    run_auth()
