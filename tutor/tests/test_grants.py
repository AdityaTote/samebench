import base64
import time
from uuid import uuid4

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from pydantic import SecretStr

from src.agent.session.schema import CallError
from src.api.modules.signaling.auth import GrantVerifier
from src.config import Settings


def test_desk_grant_contract(tmp_path):
    model = tmp_path / "model.onnx"
    model.touch()
    private = Ed25519PrivateKey.generate()
    settings = Settings(  # pyright: ignore[reportCallIssue]
        indic_smart_turn_model_path=model,
        database_url=SecretStr("postgresql://invalid"),
        voice_token_public_key_b64=SecretStr(
            base64.b64encode(private.public_key().public_bytes_raw()).decode()
        ),
        worker_probe_token=SecretStr("probe"),
        worker_metrics_token=SecretStr("metrics"),
        sarvam_api_key=SecretStr("test"),
        gemini_api_key=SecretStr("test"),
    )
    verifier = GrantVerifier(settings)
    now = int(time.time())
    claims = {
        "iss": "samebench-desk",
        "aud": "samebench-tutor",
        "scope": "voice:join",
        "sub": str(uuid4()),
        "workspace_id": str(uuid4()),
        "session_id": str(uuid4()),
        "jti": str(uuid4()),
        "iat": now,
        "exp": now + 60,
    }

    def sign(payload: dict[str, str | int], typ: str = "voice+jwt") -> str:
        return jwt.encode(payload, private, algorithm="EdDSA", headers={"typ": typ})

    assert str(verifier.verify(sign(claims)).session_id) == claims["session_id"]
    for invalid in (
        sign({**claims, "exp": now - 1}),
        sign({**claims, "scope": "wrong"}),
        sign({**claims, "aud": "wrong"}),
        sign(claims, "access+jwt"),
    ):
        with pytest.raises(CallError, match="INVALID_GRANT"):
            verifier.verify(invalid)
