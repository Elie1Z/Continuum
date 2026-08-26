"""Headless & Cloud Shell OAuth2 authentication helper for Continuum.

Designed to run seamlessly in Google Cloud Shell or any remote Linux environment
without requiring a local desktop browser or port binding.
"""

import os
import sys
import json
import logging
from urllib.parse import urlparse, parse_qs

# Allow http://localhost redirect callbacks in oauthlib
os.environ["OAUTHLIB_INSECURE_TRANSPORT"] = "1"

# Ensure src is on sys.path if needed
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src")))

# Canonical Scopes
REQUIRED_SCOPES = [
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/calendar.events",
]

logger = logging.getLogger(__name__)


def authenticate_headless(
    credentials_file: str = "credentials.json",
    token_file: str = "token.json",
    secret_name: str = "continuum-oauth-token",
    project_id: str = "continuum-506708",
):
    print("=" * 72)
    print(" CONTINUUM OAUTH AUTHORIZATION (Cloud Shell / Remote Linux)")
    print(f" Target Project: {project_id}")
    print("=" * 72)

    if not os.path.exists(credentials_file):
        print(f"\n[ERROR] Credentials file '{credentials_file}' not found.")
        print(f"Please ensure '{credentials_file}' is in the current directory: {os.path.abspath('.')}\n")
        sys.exit(1)

    print(f"\nLoading OAuth Client Secrets from '{credentials_file}'...")
    from google_auth_oauthlib.flow import Flow

    # Disable PKCE code verifier and use deterministic state to avoid session mismatches
    flow = Flow.from_client_secrets_file(
        credentials_file,
        scopes=REQUIRED_SCOPES,
        redirect_uri="http://localhost",
        autogenerate_code_verifier=False,
    )

    auth_url, _ = flow.authorization_url(
        access_type="offline",
        prompt="consent",
        state="continuum_auth",
    )

    print("\n" + "-" * 72)
    print("STEP 1: OPEN THIS BRAND NEW LINK IN YOUR BROWSER (Do not use old tabs)")
    print("-" * 72)
    print(f"\n{auth_url}\n")
    print("-" * 72)
    print("STEP 2: COMPLETE THE GOOGLE SIGN-IN")
    print("1. Sign in with your test Google account.")
    print("2. Click 'Advanced' -> 'Go to Continuum Agent (unsafe)' if prompted.")
    print("3. Click 'Continue' to grant Gmail (read-only) and Calendar (write) permissions.")
    print("4. After clicking allow, your browser redirects to a URL starting with:")
    print("   http://localhost/?state=...&code=4/0Ab...")
    print("   (Even if the page says 'This site can't be reached', that is normal!)")
    print("5. Copy the ENTIRE URL from your browser's address bar.")
    print("-" * 72)

    try:
        redirect_response = input("\nPASTE THE FULL REDIRECT URL HERE: ").strip()
    except (KeyboardInterrupt, EOFError):
        print("\nAuthorization cancelled.")
        sys.exit(1)

    if not redirect_response:
        print("[ERROR] No redirect URL provided. Authorization aborted.")
        sys.exit(1)

    # Ensure http prefix if protocol was omitted by browser address bar
    if not redirect_response.startswith("http://") and not redirect_response.startswith("https://"):
        redirect_response = "http://" + redirect_response

    # Extract code query parameter if present
    extracted_code = None
    try:
        parsed = urlparse(redirect_response)
        qs = parse_qs(parsed.query)
        if "code" in qs and qs["code"]:
            extracted_code = qs["code"][0]
    except Exception:
        pass

    print("\nExchanging authorization code for refresh-capable tokens...")
    try:
        if extracted_code:
            flow.fetch_token(code=extracted_code)
        else:
            flow.fetch_token(authorization_response=redirect_response)
        creds = flow.credentials
    except Exception as e:
        print(f"[ERROR] Token exchange failed: {e}")
        sys.exit(1)

    if not creds.refresh_token:
        print("[WARNING] No refresh_token was returned by Google. Ensure 'prompt=consent' is used.")

    token_json_str = creds.to_json()

    # 1. Save local token file
    try:
        with open(token_file, "w", encoding="utf-8") as f:
            f.write(token_json_str)
        try:
            os.chmod(token_file, 0o600)
        except Exception:
            pass
        print(f"[SUCCESS] Token saved locally to '{token_file}' (restricted permissions).")
    except Exception as e:
        print(f"[WARNING] Could not save local token file: {e}")

    # 2. Upload directly to Google Cloud Secret Manager in continuum-506708
    print(f"\nUploading token directly to Google Secret Manager ('{secret_name}')...")
    try:
        from google.cloud import secretmanager
        client = secretmanager.SecretManagerServiceClient()
        parent = f"projects/{project_id}"
        secret_path = f"{parent}/secrets/{secret_name}"

        # Create secret if it does not exist
        try:
            client.get_secret(name=secret_path)
        except Exception:
            client.create_secret(
                request={
                    "parent": parent,
                    "secret_id": secret_name,
                    "secret": {"replication": {"automatic": {}}},
                }
            )

        # Add secret version
        version = client.add_secret_version(
            request={
                "parent": secret_path,
                "payload": {"data": token_json_str.encode("utf-8")},
            }
        )
        print(f"[SUCCESS] Secret stored in Secret Manager: {version.name}")
    except Exception as e:
        print(f"[INFO] Cloud Secret Manager upload note: {e}")
        print("You can also mount token.json directly into Cloud Run or set GOOGLE_OAUTH_TOKEN_SECRET_NAME.")

    print("\n" + "=" * 72)
    print("AUTHORIZATION COMPLETE: Continuum is ready for live Cloud Run execution!")
    print("=" * 72)


if __name__ == "__main__":
    authenticate_headless()
