"""File and environment-backed runtime configuration for Samebench Recall."""

from __future__ import annotations

import socket
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

from pydantic import Field, SecretStr
from pydantic_settings import (
    BaseSettings,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
    TomlConfigSettingsSource,
)

CONFIG_FILE = Path(__file__).resolve().parents[1] / "config" / "config.toml"
DEPLOYMENT_ONLY = {
    "aws_access_key",
    "worker_probe_token",
    "aws_secret_key",
    "llm_api_key",
    "database_url",
    "rabbitmq_uri",
    "worker_metrics_token",
}


class ApplicationConfigSource(TomlConfigSettingsSource):
    def __call__(self) -> dict[str, Any]:
        return {
            name: value
            for name, value in super().__call__().items()
            if name in self.settings_cls.model_fields and name not in DEPLOYMENT_ONLY
        }


def _default_worker_id() -> str:
    return f"recall-{socket.gethostname()}"


class Settings(BaseSettings):
    """Validated startup configuration loaded from the application file and environment."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
        hide_input_in_errors=True,
    )

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        return (
            init_settings,
            env_settings,
            dotenv_settings,
            file_secret_settings,
            ApplicationConfigSource(settings_cls, toml_file=CONFIG_FILE),
        )

    # Process & ops HTTP
    app_env: Literal["development", "staging", "production", "test"]
    log_level: str
    ops_host: str
    ops_port: int = Field(ge=1, le=65535)
    worker_id: str = Field(default_factory=_default_worker_id, min_length=1)
    worker_probe_token: SecretStr = Field(default=SecretStr(""))
    worker_metrics_token: SecretStr = Field(default=SecretStr(""))
    shutdown_drain_seconds: float = Field(gt=0)

    # Database
    database_url: str = "postgresql://samebench:samebench_dev@127.0.0.1:5432/samebench"
    database_min_pool_size: int = Field(ge=1)
    database_max_pool_size: int = Field(ge=1)
    database_command_timeout_seconds: float = Field(gt=0)

    # RabbitMQ
    rabbitmq_uri: str = "amqp://samebench:samebench_dev@127.0.0.1:5672/"
    rabbitmq_work_exchange: str
    rabbitmq_events_exchange: str
    rabbitmq_completion_queue: str
    rabbitmq_completion_routing_key: str
    rabbitmq_work_queue: str
    rabbitmq_work_routing_key: str
    rabbitmq_prefetch_completion: int = Field(ge=1)
    rabbitmq_prefetch_work: int = Field(ge=1)

    # Private S3
    aws_access_key: SecretStr = Field(default=SecretStr(""))
    aws_secret_key: SecretStr = Field(default=SecretStr(""))
    aws_region: str
    aws_s3_bucket_name: str
    aws_s3_endpoint: str | None = None
    aws_s3_use_path_style: bool
    archive_max_bytes: int = Field(gt=0)

    # LLM provider (Sarvam 105B default; OpenAI-compatible non-streaming HTTPS)
    llm_provider: str
    llm_base_url: str
    llm_api_key: SecretStr = Field(default=SecretStr(""))
    llm_auth_header: Literal["api-subscription-key", "authorization"]
    llm_synthesis_model: str
    llm_analysis_model: str
    llm_synthesis_reasoning_effort: str | None
    llm_analysis_reasoning_effort: str | None
    llm_synthesis_temperature: float = Field(ge=0.0, le=2.0)
    llm_analysis_temperature: float = Field(ge=0.0, le=2.0)
    llm_max_output_tokens: int = Field(ge=128)
    llm_timeout_seconds: float = Field(gt=0)
    llm_chunk_char_limit: int = Field(ge=2000)

    # Worker concurrency, leases, retries, outbox & reaper
    storage_concurrency: int = Field(ge=1)
    llm_concurrency: int = Field(ge=1)
    job_lease_seconds: int = Field(ge=10)
    job_lease_renew_seconds: float = Field(gt=1)
    job_max_attempts: int = Field(ge=1)
    job_retry_base_seconds: float = Field(gt=0)
    job_retry_max_seconds: float = Field(gt=0)
    memory_conflict_max_retries: int = Field(ge=1)
    outbox_poll_interval_seconds: float = Field(gt=0)
    outbox_batch_size: int = Field(ge=1)
    outbox_lease_seconds: int = Field(ge=5)
    reaper_poll_interval_seconds: float = Field(gt=0)
    reaper_batch_size: int = Field(ge=1)
    readiness_check_interval_seconds: float = Field(gt=0)

    @property
    def storage_configured(self) -> bool:
        return bool(self.aws_s3_bucket_name.strip())

    @property
    def llm_configured(self) -> bool:
        return bool(self.llm_base_url.strip() and self.llm_api_key.get_secret_value().strip())

    @property
    def effective_synthesis_reasoning(self) -> str | None:
        val = (self.llm_synthesis_reasoning_effort or "").strip()
        return val or None

    @property
    def effective_analysis_reasoning(self) -> str | None:
        val = (self.llm_analysis_reasoning_effort or "").strip()
        return val or None


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached process settings."""
    return Settings()  # pyright: ignore[reportCallIssue]
