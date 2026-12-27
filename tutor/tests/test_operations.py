import base64
import os
import time

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient

from src.api.main import create_app


@pytest.mark.integration
def test_operations_startup(monkeypatch: pytest.MonkeyPatch):
    dsn = os.getenv("TUTOR_TEST_DATABASE_URL")
    asset = os.getenv("TUTOR_TEST_INDIC_MODEL")
    if not dsn or not asset:
        pytest.skip("Requires isolated migrated PostgreSQL and Indic Smart Turn")
    key = Ed25519PrivateKey.generate().public_key().public_bytes_raw()
    for setting, value in {
        "DATABASE_URL": dsn,
        "VOICE_TOKEN_PUBLIC_KEY_B64": base64.b64encode(key).decode(),
        "WORKER_PROBE_TOKEN": "probe",
        "WORKER_METRICS_TOKEN": "metrics",
        "SARVAM_API_KEY": "fixture",
        "GEMINI_API_KEY": "fixture",
        "INDIC_SMART_TURN_MODEL_PATH": asset,
    }.items():
        monkeypatch.setenv(setting, value)
    with TestClient(create_app()) as client:
        assert client.get("/health").status_code == 401
        assert client.get("/health", headers={"Authorization": "Bearer metrics"}).status_code == 403
        assert client.get("/health", headers={"Authorization": "Bearer probe"}).status_code == 200
        for _ in range(20):
            if client.get("/ready", headers={"Authorization": "Bearer probe"}).status_code == 200:
                break
            time.sleep(0.1)
        else:
            pytest.fail("Tutor readiness did not initialize")
        assert (
            client.get("/metrics", headers={"Authorization": "Bearer metrics"}).status_code == 200
        )
        assert client.post("/signaling", json={"type": "offer", "sdp": "v=0"}).status_code == 401
