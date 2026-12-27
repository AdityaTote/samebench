from pathlib import Path

import pytest

from src import config
from src.config import Settings


def test_llm_models_from_application_config(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config_file = tmp_path / "config.toml"
    config_file.write_text(
        config.CONFIG_FILE.read_text(encoding="utf-8").replace(
            'llm_analysis_model = "sarvam-105b"', 'llm_analysis_model = "fixture-analysis-model"'
        )
        + '\nllm_api_key = "ignored-file-secret"\n',
        encoding="utf-8",
    )
    monkeypatch.setattr(config, "CONFIG_FILE", config_file)
    monkeypatch.chdir(tmp_path)
    for name in ("LLM_API_KEY", "LLM_ANALYSIS_MODEL", "LLM_SYNTHESIS_MODEL"):
        monkeypatch.delenv(name, raising=False)
    settings = Settings()  # pyright: ignore[reportCallIssue]
    assert settings.llm_synthesis_model == "sarvam-105b"
    assert settings.llm_analysis_model == "fixture-analysis-model"
    assert settings.effective_synthesis_reasoning is None
    assert settings.llm_api_key.get_secret_value() == ""
    monkeypatch.setenv("LLM_ANALYSIS_MODEL", "override-model")
    monkeypatch.setenv("LLM_API_KEY", "fixture")
    settings = Settings()  # pyright: ignore[reportCallIssue]
    assert settings.llm_analysis_model == "override-model"
    assert settings.llm_api_key.get_secret_value() == "fixture"
