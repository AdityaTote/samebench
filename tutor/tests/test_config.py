from pathlib import Path

import pytest
from pydantic import ValidationError

from src import config
from src.config import CorsSettings, Settings


def test_application_config_file_and_env_precedence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    model = tmp_path / "model.onnx"
    model.touch()
    config_file = tmp_path / "config.toml"
    defaults = config.CONFIG_FILE.read_text(encoding="utf-8")
    config_file.write_text(
        defaults.replace("max_calls = 5", "max_calls = 8")
        + '\nsarvam_api_key = "must-not-load-from-file"\n',
        encoding="utf-8",
    )
    monkeypatch.setattr(config, "CONFIG_FILE", config_file)
    monkeypatch.chdir(tmp_path)
    credentials = {
        "DATABASE_URL": "postgresql://fixture",
        "VOICE_TOKEN_PUBLIC_KEY_B64": "fixture",
        "WORKER_PROBE_TOKEN": "probe",
        "WORKER_METRICS_TOKEN": "metrics",
        "INDIC_SMART_TURN_MODEL_PATH": str(model),
    }
    for name, value in credentials.items():
        monkeypatch.setenv(name, value)
    monkeypatch.delenv("SARVAM_API_KEY", raising=False)
    monkeypatch.delenv("MAX_CALLS", raising=False)
    with pytest.raises(ValidationError, match="sarvam_api_key"):
        Settings()  # pyright: ignore[reportCallIssue]

    monkeypatch.setenv("SARVAM_API_KEY", "fixture")
    settings = Settings()  # pyright: ignore[reportCallIssue]
    assert settings.max_calls == 8
    assert settings.stt_model == "saaras:v4"
    assert settings.tts_voice == "kalpit_en_edtech"
    assert settings.tts_pace == 1.05
    assert settings.sarvam_api_key.get_secret_value() == "fixture"

    monkeypatch.setenv("TTS_PACE", "2.5")
    with pytest.raises(ValidationError, match="tts_pace"):
        Settings()  # pyright: ignore[reportCallIssue]
    monkeypatch.delenv("TTS_PACE", raising=False)

    monkeypatch.setenv("MAX_CALLS", "9")
    monkeypatch.setenv("CORS_ALLOWED_ORIGINS", '["https://example.test"]')
    assert Settings().max_calls == 9  # pyright: ignore[reportCallIssue]
    assert CorsSettings().cors_allowed_origins == ["https://example.test"]  # pyright: ignore[reportCallIssue]
