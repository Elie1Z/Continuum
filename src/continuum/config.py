"""Configuration management and mode enforcement for Continuum."""

import os
from typing import Literal
from pydantic import BaseModel, Field
from dotenv import load_dotenv

load_dotenv()


class ConfigurationError(Exception):
    """Raised when environment or credentials violate strict configuration rules."""
    pass


class ContinuumConfig(BaseModel):
    """Strongly typed application configuration."""
    mode: Literal["live", "test"] = Field(
        default_factory=lambda: os.environ.get("CONTINUUM_MODE", "test").lower()  # type: ignore
    )
    port: int = Field(
        default_factory=lambda: int(os.environ.get("PORT", "8080"))
    )
    calendar_id: str = Field(
        default_factory=lambda: os.environ.get("GOOGLE_CALENDAR_ID", "primary")
    )
    pubsub_topic: str = Field(
        default_factory=lambda: os.environ.get(
            "GMAIL_PUBSUB_TOPIC",
            "projects/continuum-506708/topics/continuum-gmail-topic",
        )
    )
    user_timezone: str = Field(
        default_factory=lambda: os.environ.get("CONTINUUM_USER_TIMEZONE", "UTC")
    )
    token_file: str = Field(
        default_factory=lambda: os.environ.get("GOOGLE_CALENDAR_TOKEN_FILE", "token.json")
    )
    credentials_file: str = Field(
        default_factory=lambda: os.environ.get("GOOGLE_OAUTH_CREDENTIALS_FILE", "credentials.json")
    )
    service_account_file: str | None = Field(
        default_factory=lambda: os.environ.get("GOOGLE_APPLICATION_CREDENTIALS")
    )

    def validate_live_requirements(self) -> None:
        """Enforce that LIVE mode cannot run without real credentials."""
        if self.mode == "live":
            has_token = os.path.exists(self.token_file)
            has_sa = bool(self.service_account_file and os.path.exists(self.service_account_file))
            if not has_token and not has_sa:
                raise ConfigurationError(
                    "FATAL: CONTINUUM_MODE=live requires valid Google credentials!\n"
                    f"Neither OAuth user token ('{self.token_file}') nor Service Account ('{self.service_account_file}') was found.\n"
                    "Continuum refuses to start in live mode with simulated mocks."
                )


def load_config() -> ContinuumConfig:
    """Load configuration from environment and validate."""
    config = ContinuumConfig()
    return config
