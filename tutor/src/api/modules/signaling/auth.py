import base64

import jwt
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from pydantic import ValidationError

from src.agent.session.schema import CallError, Grant
from src.config import Settings


class GrantVerifier:
    def __init__(self, settings: Settings) -> None:
        self.key = Ed25519PublicKey.from_public_bytes(
            base64.b64decode(settings.voice_token_public_key_b64.get_secret_value(), validate=True)
        )
        self.issuer = settings.voice_signing_issuer
        self.audience = settings.voice_signing_audience

    def verify(self, token: str) -> Grant:
        try:
            if jwt.get_unverified_header(token).get("typ") != "voice+jwt":
                raise CallError("INVALID_GRANT", 401)
            claims = jwt.decode(
                token,
                self.key,
                algorithms=["EdDSA"],
                issuer=self.issuer,
                audience=self.audience,
                options={"require": ["exp", "iat", "sub", "jti"]},
            )
            if claims.get("scope") != "voice:join":
                raise CallError("INVALID_GRANT", 401)
            return Grant.model_validate(claims)
        except (jwt.InvalidTokenError, ValidationError) as exc:
            raise CallError("INVALID_GRANT", 401) from exc
