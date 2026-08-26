"""Setup and start a live Gmail watch for the authenticated mailbox."""

import os
import sys
import json
from continuum.config import load_config
from continuum.ingress.gmail.client import LiveGmailClient
from continuum.storage.repository import DurableJsonStateRepository
from continuum.ingress.gmail.checkpoint import GmailHistoryCheckpointManager


def start_watch(topic_name: str | None = None):
    print("=" * 70)
    print("CONTINUUM GMAIL USERS.WATCH SETUP")
    print("=" * 70)

    cfg = load_config()
    target_topic = topic_name or cfg.pubsub_topic

    if not os.path.exists(cfg.token_file) and not os.environ.get("GOOGLE_APPLICATION_CREDENTIALS"):
        print(f"\n[ERROR] '{cfg.token_file}' not found!")
        print("Please authenticate first by running:\n  python scripts/authenticate_google.py\n")
        sys.exit(1)

    print(f"\nAuthenticating with '{cfg.token_file}'...")
    client = LiveGmailClient(token_file=cfg.token_file)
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

        # Establish baseline checkpoint in durable storage
        storage_path = os.environ.get("CONTINUUM_STORAGE_FILE", "continuum_state.json")
        repo = DurableJsonStateRepository(file_path=storage_path)
        chk = GmailHistoryCheckpointManager(repo)
        chk.save_checkpoint(email_address, str(history_id), expiration)
        print(f"\nBaseline checkpoint recorded in '{storage_path}'. Initial notifications will not trigger false changes.")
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
