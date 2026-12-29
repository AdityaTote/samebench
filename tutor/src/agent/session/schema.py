from uuid import UUID

from pydantic import BaseModel


class Grant(BaseModel):
    sub: UUID
    workspace_id: UUID
    session_id: UUID
    jti: UUID


class Claim(BaseModel):
    session_id: UUID
    user_id: UUID
    workspace_id: UUID
    owner: str
    generation: int
    budget: int
    duration: int
    remainder_ms: int = 0
    transcript_offset_ms: int = 0
    reconnecting: bool = False


class CallError(Exception):
    def __init__(self, code: str, status: int = 409) -> None:
        self.code = code
        self.status = status
        super().__init__(code)
