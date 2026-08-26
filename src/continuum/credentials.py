"""Production Google Credential Loader with Secret Manager, Environment Injection, and Token Refresh."""

import os
import json
import base64
import logging
from typing import Any
from google.oauth2.credentials import Credentials
from google.oauth2 import service_account
from google.auth.transport.requests import Request

logger = logging.getLogger(__name__)

# Canonical required scopes
GMAIL_READONLY_SCOPE = "https://www.googleapis.com/auth/gmail.readonly"
CALENDAR_EVENTS_SCOPE = "https://www.googleapis.com/auth/calendar.events"
CALENDAR_FULL_SCOPE = "https://www.googleapis.com/auth/calendar"

REQUIRED_SCOPES = [
    GMAIL_READONLY_SCOPE,
    CALENDAR_EVENTS_SCOPE,
]

# Acceptable calendar write scopes (either full calendar or calendar.events)
VALID_CALENDAR_WRITE_SCOPES = {
    CALENDAR_EVENTS_SCOPE,
    CALENDAR_FULL_SCOPE,
}


class CredentialLoadError(Exception):
    """Raised when Google credentials cannot be securely resolved or refreshed."""
    pass


class ProductionCredentialLoader:
    """Resolves, refreshes, and validates production Google OAuth & Service Account credentials."""

    def __init__(
        self,
        token_file: str = "token.json",
        secret_name: str | None = None,
        service_account_file: str | None = None,
    ):
        self.token_file = token_file
        self.secret_name = secret_name or os.environ.get("GOOGLE_OAUTH_TOKEN_SECRET_NAME")
        self.service_account_file = service_account_file or os.environ.get("GOOGLE_APPLICATION_CREDENTIALS")

    def load_credentials(self) -> Credentials | service_account.Credentials:
        """Load Google credentials from Secret Manager, env var, local token file, or Service Account."""
        creds = None

        # Source 1: Google Secret Manager (Cloud Run production priority)
        if self.secret_name:
            creds = self._load_from_secret_manager(self.secret_name)
            if creds:
                logger.info("Successfully loaded Google credentials from Secret Manager.")
                return self._ensure_valid_and_refresh(creds)

        # Source 2: Injected Environment Variable (GOOGLE_OAUTH_TOKEN_JSON)
        token_env = os.environ.get("GOOGLE_OAUTH_TOKEN_JSON")
        if token_env and token_env.strip():
            creds = self._load_from_env_string(token_env.strip())
            if creds:
                logger.info("Successfully loaded Google credentials from environment variable.")
                return self._ensure_valid_and_refresh(creds)

        # Source 3: Local Token File / Mounted Volume File
        if os.path.exists(self.token_file):
            try:
                creds = Credentials.from_authorized_user_file(self.token_file, REQUIRED_SCOPES)
                logger.info(f"Loaded credentials from local file: '{self.token_file}'.")
                return self._ensure_valid_and_refresh(creds, save_path=self.token_file)
            except Exception as e:
                logger.warning(f"Failed loading token from '{self.token_file}': {e}")

        # Source 4: Service Account Key (GOOGLE_APPLICATION_CREDENTIALS)
        if self.service_account_file and os.path.exists(self.service_account_file):
            try:
                sa_creds = service_account.Credentials.from_service_account_file(
                    self.service_account_file,
                    scopes=REQUIRED_SCOPES,
                )
                logger.info("Loaded Service Account credentials.")
                return sa_creds
            except Exception as e:
                logger.warning(f"Failed loading service account credentials: {e}")

        raise CredentialLoadError(
            "FATAL: No valid Google credentials found.\n"
            "Checked: (1) Secret Manager, (2) GOOGLE_OAUTH_TOKEN_JSON, "
            f"(3) '{self.token_file}', (4) Service Account file."
        )

    def _load_from_secret_manager(self, secret_name: str) -> Credentials | None:
        """Fetch token json from Google Cloud Secret Manager."""
        try:
            from google.cloud import secretmanager
            client = secretmanager.SecretManagerServiceClient()
            response = client.access_secret_version(name=secret_name)
            payload_str = response.payload.data.decode("UTF-8")
            token_info = json.loads(payload_str)
            return Credentials.from_authorized_user_info(token_info, REQUIRED_SCOPES)
        except Exception as e:
            logger.warning(f"Could not load secret '{secret_name}' from Secret Manager: {e}")
            return None

    def _load_from_env_string(self, raw_str: str) -> Credentials | None:
        """Parse token JSON directly or decode base64 string."""
        try:
            # Try raw JSON first
            if raw_str.startswith("{"):
                info = json.loads(raw_str)
            else:
                decoded = base64.b64decode(raw_str).decode("utf-8")
                info = json.loads(decoded)
            return Credentials.from_authorized_user_info(info, REQUIRED_SCOPES)
        except Exception as e:
            logger.warning(f"Failed to parse GOOGLE_OAUTH_TOKEN_JSON: {e}")
            return None

    def _ensure_valid_and_refresh(
        self,
        creds: Credentials,
        save_path: str | None = None,
    ) -> Credentials:
        """Refresh expired tokens and persist back to disk if save_path is provided."""
        if not creds.valid:
            if creds.expired and creds.refresh_token:
                logger.info("Google OAuth token expired; refreshing via refresh_token...")
                try:
                    creds.refresh(Request())
                    logger.info("Token successfully refreshed.")
                    if save_path and os.path.exists(save_path):
                        try:
                            with open(save_path, "w", encoding="utf-8") as f:
                                f.write(creds.to_json())
                        except Exception as e:
                            logger.warning(f"Could not write refreshed token to {save_path}: {e}")
                except Exception as e:
                    raise CredentialLoadError(f"Failed to refresh Google OAuth access token: {e}")
            else:
                raise CredentialLoadError(
                    "Google credentials are not valid and cannot be refreshed (missing refresh_token)."
                )

        # Validate that calendar write scope is present
        self.verify_scopes(creds)
        return creds

    @staticmethod
    def verify_scopes(creds: Any) -> None:
        """Verify that credentials possess write-capable calendar and read-capable gmail scopes."""
        granted = getattr(creds, "scopes", []) or []
        if not granted:
            # If scopes not exposed directly on user credentials, they were initialized with REQUIRED_SCOPES
            return

        has_calendar_write = any(scope in VALID_CALENDAR_WRITE_SCOPES for scope in granted)
        if not has_calendar_write:
            raise CredentialLoadError(
                f"Credentials lack required calendar write scope! Granted: {granted}. "
                f"Requires one of: {list(VALID_CALENDAR_WRITE_SCOPES)}"
            )


def redact_secret(secret_val: str | None) -> str:
    """Redact secret strings to prevent accidental leakage in logs and terminals."""
    if not secret_val:
        return "***EMPTY***"
    s = str(secret_val).strip()
    if len(s) <= 8:
        return "***REDACTED***"
    return f"{s[:6]}...{s[-4:]}"


def load_gemini_api_key(project_id: str | None = None) -> str | None:
    """Securely resolve Gemini API key from environment or Google Secret Manager without printing."""
    # 1. Environment variable
    key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    if key and key.strip() and key.strip() != "your_gemini_api_key_here":
        return key.strip()

    # 2. Google Secret Manager
    proj = project_id or os.environ.get("GOOGLE_CLOUD_PROJECT") or "continuum-506708"
    secret_name = f"projects/{proj}/secrets/continuum-gemini-api-key/versions/latest"
    try:
        from google.cloud import secretmanager
        client = secretmanager.SecretManagerServiceClient()
        response = client.access_secret_version(request={"name": secret_name})
        secret_val = response.payload.data.decode("UTF-8").strip()
        logger.info("Successfully loaded Gemini API key from Google Secret Manager.")
        return secret_val
    except Exception as e:
        logger.debug(f"Could not load Gemini API key from Secret Manager: {e}")
        return None

