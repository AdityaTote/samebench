from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="INDEX_", env_file=".env")

    database_url: SecretStr
    rabbitmq_url: SecretStr
    s3_endpoint: str | None = None
    s3_region: str = "us-east-1"
    s3_bucket: str = Field(min_length=1)
    gemini_api_key: SecretStr
    probe_tokens: list[SecretStr]
    metrics_tokens: list[SecretStr]
    concurrency: int = Field(default=2, ge=1, le=16)
    prefetch: int = Field(default=4, ge=1, le=64)
    lease_seconds: int = Field(default=60, ge=15)
    drain_seconds: int = Field(default=30, ge=1, le=300)
    max_input_bytes: int = Field(default=50 * 1024 * 1024, ge=8192, le=100 * 1024 * 1024)
    allow_remote: bool = False
    document_parsers: bool = False
    legacy_office: bool = False
    browser_executable: Path | None = None
    speech_model: Path | None = None
    pdf_models: Path | None = None
    tessdata: Path | None = None
    semantic_model: Path | None = None
