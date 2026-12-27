from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import Field, SecretStr
from pydantic_settings import (
    BaseSettings,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
    TomlConfigSettingsSource,
)

CONFIG_FILE = Path(__file__).resolve().parents[1] / "config" / "config.toml"
DEPLOYMENT_ONLY = {
    "probe_tokens",
    "database_url",
    "rabbitmq_url",
    "metrics_tokens",
}


class ApplicationConfigSource(TomlConfigSettingsSource):
    def __call__(self) -> dict[str, Any]:
        return {
            name: value
            for name, value in super().__call__().items()
            if name in self.settings_cls.model_fields and name not in DEPLOYMENT_ONLY
        }


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="INDEX_", env_file=".env", hide_input_in_errors=True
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

    database_url: SecretStr
    rabbitmq_url: SecretStr
    s3_endpoint: str | None = None
    s3_region: str
    s3_bucket: str = Field(min_length=1)
    probe_tokens: list[SecretStr]
    metrics_tokens: list[SecretStr]
    concurrency: int = Field(ge=1, le=16)
    prefetch: int = Field(ge=1, le=64)
    lease_seconds: int = Field(ge=15)
    drain_seconds: int = Field(ge=1, le=300)
    max_input_bytes: int = Field(ge=8192, le=100 * 1024 * 1024)
    allow_remote: bool
    allow_youtube: bool = False
    youtube_languages: tuple[
        Annotated[str, Field(pattern=r"^[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})*$")], ...
    ] = Field(default=("en", "hi", "mr"), min_length=1, max_length=16)
    document_parsers: bool
    legacy_office: bool
    browser_executable: Path | None = None
    speech_model: Path | None = None
    pdf_models: Path | None = None
    tessdata: Path | None = None
    semantic_model: Path | None = None
    embedding_model: Literal["multilingual-e5-base"]
    embedding_dimensions: int = Field(ge=768, le=768)
    embedding_profile: Literal["multilingual-e5-base:768:search:v1"]
    embedding_model_path: Path
