from pathlib import Path

import pytest
from pydantic import ValidationError

from src import config
from src.config import Settings


def test_file_settings_and_embedding_profile(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config_file = tmp_path / "config.toml"
    config_file.write_text(
        config.CONFIG_FILE.read_text(encoding="utf-8").replace("concurrency = 2", "concurrency = 3")
        + '\ndatabase_url = "ignored-file-secret"\n',
        encoding="utf-8",
    )
    monkeypatch.setattr(config, "CONFIG_FILE", config_file)
    monkeypatch.chdir(tmp_path)
    for name, value in {
        "INDEX_DATABASE_URL": "postgresql://fixture",
        "INDEX_RABBITMQ_URL": "amqp://fixture",
        "INDEX_S3_BUCKET": "fixture",
        "INDEX_PROBE_TOKENS": '["probe"]',
        "INDEX_METRICS_TOKENS": '["metrics"]',
    }.items():
        monkeypatch.setenv(name, value)
    monkeypatch.delenv("INDEX_CONCURRENCY", raising=False)
    settings = Settings()  # pyright: ignore[reportCallIssue]
    assert settings.concurrency == 3
    assert settings.allow_youtube is False
    assert settings.youtube_languages == ("en", "hi", "mr")
    monkeypatch.setenv("INDEX_ALLOW_YOUTUBE", "true")
    assert Settings().allow_youtube is True  # pyright: ignore[reportCallIssue]
    assert settings.embedding_model == "multilingual-e5-base"
    assert settings.embedding_dimensions == 768
    assert settings.embedding_profile == "multilingual-e5-base:768:search:v1"
    monkeypatch.setenv("INDEX_CONCURRENCY", "4")
    assert Settings().concurrency == 4  # pyright: ignore[reportCallIssue]
    monkeypatch.setenv("INDEX_EMBEDDING_DIMENSIONS", "3072")
    with pytest.raises(ValidationError, match="embedding_dimensions"):
        Settings()  # pyright: ignore[reportCallIssue]
