"""Application configuration for LedgerGuard backend."""

from __future__ import annotations

from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SAMPLES_DIR = PROJECT_ROOT / "samples" / "generated"
DATA_DIR = PROJECT_ROOT / "backend" / "data"


class Settings(BaseSettings):
    """Runtime settings loaded from root .env or backend/.env."""

    model_config = SettingsConfigDict(
        env_file=(str(PROJECT_ROOT / ".env"), str(PROJECT_ROOT / "backend" / ".env")),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Nebius Token Factory (direct OpenAI-compatible endpoint, no third-party routers)
    nebius_api_key: str = ""
    nebius_base_url: str = "https://api.tokenfactory.nebius.com/v1/"
    nebius_vl_model: str = "nvidia/Nemotron-3.5-Super-VL"
    nebius_fast_model: str = "nvidia/Nemotron-3_5-Lightning"

    # Tavily API
    tavily_api_key: str = ""

    # Composio API
    composio_api_key: str = ""
    composio_entity_id: str = "default"
    composio_spreadsheet_id: str = ""
    composio_slack_channel: str = "finance-alerts"
    composio_dispute_to_email: str = ""

    # Runtime behavior
    ledgerguard_mode: str = "auto"  # auto | live | sandbox
    backend_cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000"

    @property
    def nebius_live(self) -> bool:
        return self.ledgerguard_mode != "sandbox" and bool(self.nebius_api_key.strip())

    @property
    def tavily_live(self) -> bool:
        return self.ledgerguard_mode != "sandbox" and bool(self.tavily_api_key.strip())

    @property
    def composio_live(self) -> bool:
        return self.ledgerguard_mode != "sandbox" and bool(self.composio_api_key.strip())

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.backend_cors_origins.split(",") if o.strip()]


settings = Settings()
