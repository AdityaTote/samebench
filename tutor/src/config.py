from pathlib import Path
from typing import Any

from pydantic import Field, FilePath, SecretStr, model_validator
from pydantic_settings import (
    BaseSettings,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
    TomlConfigSettingsSource,
)

CONFIG_FILE = Path(__file__).resolve().parents[1] / "config" / "config.toml"


class ApplicationConfigSource(TomlConfigSettingsSource):
    def __call__(self) -> dict[str, Any]:
        values = super().__call__()
        # Credentials are supplied by deployment, never by the application file.
        return {
            name: value
            for name, value in values.items()
            if name in self.settings_cls.model_fields
            and self.settings_cls.model_fields[name].annotation is not SecretStr
        }


class CorsSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", hide_input_in_errors=True)
    cors_allowed_origins: list[str]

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


class Settings(CorsSettings):
    database_url: SecretStr
    voice_token_public_key_b64: SecretStr
    worker_probe_token: SecretStr = Field(min_length=1)
    worker_metrics_token: SecretStr = Field(min_length=1)
    sarvam_api_key: SecretStr = Field(min_length=1)
    embedding_model_path: Path

    voice_signing_issuer: str
    voice_signing_audience: str
    indic_smart_turn_model_path: FilePath
    ice_servers: list[str]
    max_calls: int = Field(ge=1)
    lease_seconds: int = Field(ge=6)
    shutdown_drain_seconds: int = Field(ge=1)
    database_min_pool_size: int = Field(ge=1)
    database_max_pool_size: int = Field(ge=1)
    database_command_timeout_seconds: float = Field(gt=0)
    http_timeout_seconds: float = Field(gt=0)
    recovery_interval_seconds: float = Field(gt=0)
    peer_connection_timeout_seconds: int = Field(ge=1)
    stt_model: str = Field(min_length=1)
    llm_model: str = Field(min_length=1)
    tts_model: str = Field(min_length=1)
    tts_voice: str = Field(min_length=1)
    tts_pace: float = Field(ge=0.5, le=2.0)

    llm_context_limit: int = Field(default=32_000, ge=1_024)
    llm_max_tokens: int = Field(default=2_048, ge=64)
    llm_system_and_tools_target: int = Field(default=4_000, ge=256)
    llm_learner_context_target: int = Field(default=3_500, ge=128)
    llm_history_target: int = Field(default=8_000, ge=256)
    llm_retrieval_target: int = Field(default=8_000, ge=256)
    llm_skills_and_tools_target: int = Field(default=3_000, ge=256)
    llm_safety_margin: int = Field(default=3_452, ge=0)
    llm_tokenizer_path: str | None = None

    @model_validator(mode="after")
    def validate_pool_bounds(self) -> "Settings":
        if self.database_min_pool_size > self.database_max_pool_size:
            raise ValueError("database_min_pool_size exceeds database_max_pool_size")
        if self.llm_max_tokens + self.llm_safety_margin >= self.llm_context_limit:
            raise ValueError(
                "llm_max_tokens + llm_safety_margin must be less than llm_context_limit"
            )
        return self
