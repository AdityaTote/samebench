"""Environment-backed runtime configuration for Samebench Recall."""

from __future__ import annotations

import socket
from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


def _default_worker_id() -> str:
    return f"recall-{socket.gethostname()}"


class Settings(BaseSettings):
    """Validated startup configuration loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Process & ops HTTP
    app_env: Literal["development", "staging", "production", "test"] = "development"
    log_level: str = "info"
    ops_host: str = "127.0.0.1"
    ops_port: int = Field(default=8091, ge=1, le=65535)
    worker_id: str = Field(default_factory=_default_worker_id, min_length=1)
    worker_probe_token: SecretStr = Field(default=SecretStr(""))
    worker_metrics_token: SecretStr = Field(default=SecretStr(""))
    shutdown_drain_seconds: float = Field(default=20.0, gt=0)

    # Database
    database_url: str = "postgresql://samebench:samebench_dev@127.0.0.1:5432/samebench"
    database_min_pool_size: int = Field(default=2, ge=1)
    database_max_pool_size: int = Field(default=10, ge=1)
    database_command_timeout_seconds: float = Field(default=10.0, gt=0)

    # RabbitMQ
    rabbitmq_uri: str = "amqp://samebench:samebench_dev@127.0.0.1:5672/"
    rabbitmq_work_exchange: str = "samebench.work"
    rabbitmq_events_exchange: str = "samebench.events"
    rabbitmq_completion_queue: str = "recall.sessions.v1"
    rabbitmq_completion_routing_key: str = "session.completed.v1"
    rabbitmq_work_queue: str = "recall.work.v1"
    rabbitmq_work_routing_key: str = "recall.task.v1"
    rabbitmq_prefetch_completion: int = Field(default=8, ge=1)
    rabbitmq_prefetch_work: int = Field(default=8, ge=1)

    # Private S3
    aws_access_key: SecretStr = Field(default=SecretStr(""))
    aws_secret_key: SecretStr = Field(default=SecretStr(""))
    aws_region: str = "us-east-1"
    aws_s3_bucket_name: str = "samebench-private"
    aws_s3_endpoint: str | None = None
    aws_s3_use_path_style: bool = False
    archive_max_bytes: int = Field(default=25 * 1024 * 1024, gt=0)

    # LLM provider (Sarvam 105B default; OpenAI-compatible non-streaming HTTPS)
    llm_provider: str = "sarvam"
    llm_base_url: str = "https://api.sarvam.ai/v2"
    llm_api_key: SecretStr = Field(default=SecretStr(""))
    llm_auth_header: Literal["api-subscription-key", "authorization"] = "api-subscription-key"
    llm_synthesis_model: str = "sarvam-105b"
    llm_analysis_model: str = "sarvam-105b"
    llm_synthesis_reasoning_effort: str | None = None
    llm_analysis_reasoning_effort: str | None = "medium"
    llm_synthesis_temperature: float = Field(default=0.4, ge=0.0, le=2.0)
    llm_analysis_temperature: float = Field(default=0.6, ge=0.0, le=2.0)
    llm_max_output_tokens: int = Field(default=4096, ge=128)
    llm_timeout_seconds: float = Field(default=60.0, gt=0)
    llm_chunk_char_limit: int = Field(default=24000, ge=2000)

    # Worker concurrency, leases, retries, outbox & reaper
    storage_concurrency: int = Field(default=4, ge=1)
    llm_concurrency: int = Field(default=4, ge=1)
    job_lease_seconds: int = Field(default=90, ge=10)
    job_lease_renew_seconds: float = Field(default=25.0, gt=1)
    job_max_attempts: int = Field(default=4, ge=1)
    job_retry_base_seconds: float = Field(default=5.0, gt=0)
    job_retry_max_seconds: float = Field(default=300.0, gt=0)
    memory_conflict_max_retries: int = Field(default=3, ge=1)
    outbox_poll_interval_seconds: float = Field(default=1.0, gt=0)
    outbox_batch_size: int = Field(default=20, ge=1)
    outbox_lease_seconds: int = Field(default=30, ge=5)
    reaper_poll_interval_seconds: float = Field(default=15.0, gt=0)
    reaper_batch_size: int = Field(default=20, ge=1)
    readiness_check_interval_seconds: float = Field(default=5.0, gt=0)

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
    return Settings()
