"""Setup and start a live Gmail watch for the authenticated mailbox."""

import os
import sys
import json

# Ensure src is on sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src")))

from continuum.config import load_config
from continuum.credentials import ProductionCredentialLoader
from continuum.ingress.gmail.client import LiveGmailClient
from continuum.storage.repository import FirestoreStateRepository, DurableJsonStateRepository
from continuum.ingress.gmail.checkpoint import GmailHistoryCheckpointManager


def start_watch(topic_name: str | None = None):
    print("=" * 70)
    print("CONTINUUM GMAIL USERS.WATCH SETUP")
    print("=" * 70)

    cfg = load_config()
    target_topic = topic_name or cfg.pubsub_topic or "projects/continuum-506708/topics/continuum-gmail-topic"

    print("\nLoading credentials...")
    loader = ProductionCredentialLoader(
        token_file=cfg.token_file,
        secret_name=os.environ.get("GOOGLE_OAUTH_TOKEN_SECRET_NAME", "continuum-oauth-token"),
        service_account_file=cfg.service_account_file,
    )
    try:
        creds = loader.load_credentials()
    except Exception as e:
        print(f"[ERROR] Could not load Google credentials: {e}")
        print("Ensure 'token.json' exists or secret 'continuum-oauth-token' is accessible.")
        sys.exit(1)

    client = LiveGmailClient(credentials=creds)
    if not client.service:
        print("[ERROR] Failed to initialize Gmail API client.")
        sys.exit(1)

    # Get user profile email
    profile = client.service.users().getProfile(userId="me").execute()
    email_address = profile.get("emailAddress", "unknown")
    print(f"Authenticated Mailbox: {email_address}")
    print(f"Target Pub/Sub Topic:  {target_topic}")

    print("\nCalling Gmail API: users.watch(userId='me', labelIds=['INBOX'])...")
    try:
        response = client.watch_mailbox(topic_name=target_topic, label_ids=["INBOX"])
        history_id = response.get("historyId")
        expiration = response.get("expiration")

        print("\n[SUCCESS] Gmail Watch Established!")
        print(f"  Mailbox Identity:    {email_address}")
        print(f"  Initial History ID:  {history_id}")
        print(f"  Watch Expiration:    {expiration} (ms timestamp)")

        # Record baseline checkpoint in Firestore (or fallback to local JSON)
        project_id = os.environ.get("GOOGLE_CLOUD_PROJECT", "continuum-506708")
        try:
            repo = FirestoreStateRepository(project_id=project_id)
            backend_name = f"Google Cloud Firestore ({project_id})"
        except Exception as fe:
            print(f"[INFO] Firestore connection note: {fe}. Saving to local JSON store.")
            repo = DurableJsonStateRepository()
            backend_name = "local JSON state store"

        chk = GmailHistoryCheckpointManager(repo)
        chk.save_checkpoint(email_address, str(history_id), expiration)
        print(f"\nBaseline checkpoint recorded in {backend_name}.")
        print("Initial notifications will establish baseline without triggering retroactive changes.")
        return response
    except Exception as e:
        print(f"\n[WATCH SETUP FAILED] {e}")
        print("\nCommon Causes:")
        print("1. Google Cloud Pub/Sub topic does not exist.")
        print("2. Topic has not granted 'roles/pubsub.publisher' to:")
        print("   serviceAccount:gmail-api-push@system.gserviceaccount.com")
        sys.exit(1)


if __name__ == "__main__":
    topic_arg = sys.argv[1] if len(sys.argv) > 1 else None
    start_watch(topic_arg)
