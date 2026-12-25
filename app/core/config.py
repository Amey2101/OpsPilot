"""Application configuration, loaded from environment variables.

This is the single place where the app reads configuration. Nothing else in the
codebase should call ``os.environ`` directly, and no credentials are hardcoded.

Pydantic Settings reads, in order of precedence:
  1. real environment variables (set by Docker, the shell, CI, ...)
  2. the values in a local ``.env`` file (git-ignored, never committed)
  3. the defaults declared on :class:`Settings`
"""

from functools import lru_cache
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

Environment = Literal["local", "docker", "test", "production"]


class Settings(BaseSettings):
    """Typed application settings.

    Field names are mapped to environment variables case-insensitively, so
    ``app_environment`` is populated from ``APP_ENVIRONMENT``.
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # --- application ----------------------------------------------------
    app_name: str = "OpsPilot"
    app_environment: Environment = "local"
    debug: bool = False
    log_level: str = "INFO"

    # --- http server ----------------------------------------------------
    # 0.0.0.0 means "listen on every interface". This is required inside a
    # container; localhost would make the service unreachable from the host.
    api_host: str = "0.0.0.0"
    api_port: int = 8000

    # --- database -------------------------------------------------------
    # Required: there is no sensible default, and inventing one would hide a
    # missing configuration. In Docker this is built by docker-compose from the
    # POSTGRES_* variables and points at the `postgres` service name, not
    # localhost, because Compose puts containers on a shared network where the
    # service name is the hostname.
    database_url: str

    # --- observability --------------------------------------------------
    loki_url: str = "http://host.docker.internal:3100"
    loki_tenant_id: str = "opspilot"

    prometheus_url: str = "http://host.docker.internal:9090"
    prometheus_namespace: str = "opspilot-demo"

    observability_timeout_seconds: float = 10.0


@lru_cache
def get_settings() -> Settings:
    """Return the cached settings instance.

    ``lru_cache`` guarantees the environment is parsed once per process and
    that every module receives the same object.
    """
    return Settings()
