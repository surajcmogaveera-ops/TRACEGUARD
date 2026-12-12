"""Application configuration for TRACEGUARD."""

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    """Immutable runtime settings loaded from environment variables."""

    app_name: str = os.getenv("TRACEGUARD_APP_NAME", "TRACEGUARD")
    app_version: str = os.getenv("TRACEGUARD_APP_VERSION", "0.1.0")
    database_url: str = os.getenv("TRACEGUARD_DATABASE_URL", "sqlite:///./traceguard.db")
    environment: str = os.getenv("TRACEGUARD_ENV", "development")


settings = Settings()
