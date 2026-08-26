"""Continuum Cloud Run production server entrypoint with strict mode enforcement."""

import os
import logging
from fastapi import FastAPI
from continuum.config import load_config, ContinuumConfig, ConfigurationError
from continuum.credentials import ProductionCredentialLoader, CredentialLoadError
from continuum.pipeline import ReconciliationPipeline
from continuum.storage.repository import InMemoryStateRepository, FirestoreStateRepository
from continuum.actuators.calendar import GoogleCalendarAPIAdapter, InMemoryCalendarAdapter
from continuum.ingress.gmail.client import LiveGmailClient, MockGmailClient
from continuum.ingress.gmail.checkpoint import GmailHistoryCheckpointManager
from continuum.ingress.gmail.source import GmailEventSource
from continuum.ingress.boundary import create_app

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("continuum.server")


def build_app(config: ContinuumConfig | None = None) -> FastAPI:
    """Build and configure the FastAPI application based on explicit CONTINUUM_MODE."""
    cfg = config or load_config()

    # 1. Strict Live Validation: Never silently fall back to mocks in production
    cfg.validate_live_requirements()

    if cfg.mode == "live":
        # Live Mode: Secure Credential Loading & Cloud Firestore Managed Persistence
        loader = ProductionCredentialLoader(
            token_file=cfg.token_file,
            secret_name=os.environ.get("GOOGLE_OAUTH_TOKEN_SECRET_NAME"),
            service_account_file=cfg.service_account_file,
        )
        try:
            creds = loader.load_credentials()
        except CredentialLoadError as e:
            raise ConfigurationError(f"FATAL: Live mode credentials could not be loaded: {e}")

        gmail_client = LiveGmailClient(credentials=creds)
        if not gmail_client.service:
            raise ConfigurationError("FATAL: LiveGmailClient service failed to initialize.")

        calendar_adapter = GoogleCalendarAPIAdapter(calendar_id=cfg.calendar_id, credentials=creds)
        if not calendar_adapter.service:
            raise ConfigurationError("FATAL: GoogleCalendarAPIAdapter service failed to initialize.")

        # Live Mode MUST use managed persistent Firestore backend (never local JSON files)
        try:
            repo = FirestoreStateRepository(project_id=os.environ.get("GOOGLE_CLOUD_PROJECT", "continuum-506708"))
        except Exception as e:
            raise ConfigurationError(f"FATAL: Live mode requires connected Google Cloud Firestore persistence: {e}")

        logger.info("Initialized LIVE mode with Firestore managed state backend.")
    else:
        # Test Mode: Hermetic In-Memory Adapters
        gmail_client = MockGmailClient()
        calendar_adapter = InMemoryCalendarAdapter()
        repo = InMemoryStateRepository()
        logger.info("Initialized TEST mode with in-memory adapters.")

    pipeline = ReconciliationPipeline(
        repository=repo,
        calendar_adapter=calendar_adapter,
    )

    checkpoint_mgr = GmailHistoryCheckpointManager(repo)
    gmail_source = GmailEventSource(
        pipeline=pipeline,
        gmail_client=gmail_client,
        checkpoint_manager=checkpoint_mgr,
    )

    app = create_app(pipeline=pipeline, gmail_event_source=gmail_source)

    @app.get("/health")
    def health():
        return {
            "status": "healthy",
            "mode": cfg.mode,
            "port": cfg.port,
            "calendar_id": cfg.calendar_id,
            "pubsub_topic": cfg.pubsub_topic,
            "repository_type": repo.__class__.__name__,
            "live_adapters_connected": cfg.mode == "live",
        }

    return app


# Application instance for Uvicorn / Cloud Run
app = build_app()


if __name__ == "__main__":
    import uvicorn
    cfg = load_config()
    uvicorn.run("continuum.server:app", host="0.0.0.0", port=cfg.port, reload=False)
