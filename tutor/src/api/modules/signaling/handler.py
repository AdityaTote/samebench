from typing import Annotated, Literal

import asyncpg
import structlog
from fastapi import APIRouter, Depends, Header
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from src.agent.session.schema import CallError
from src.api.dependency import runtime
from src.api.lifespan import Runtime

router = APIRouter()


class Offer(BaseModel):
    type: Literal["offer"]
    sdp: str = Field(min_length=1, max_length=100000)


@router.post("/signaling")
async def signaling(
    offer: Offer,
    state: Annotated[Runtime, Depends(runtime)],
    authorization: Annotated[str, Header()] = "",
):
    try:
        if not authorization.startswith("Bearer "):
            raise CallError("INVALID_GRANT", 401)
        grant = state.verifier.verify(authorization[7:])
        if not state.ready:
            raise CallError("DEPENDENCY_UNAVAILABLE", 503)
        return await state.registry.negotiate(grant, offer.sdp)
    except CallError as exc:
        return JSONResponse(
            {"error": exc.code, "message": exc.code.replace("_", " ").capitalize()},
            status_code=exc.status,
        )
    except (asyncpg.PostgresError, TimeoutError, OSError):
        return JSONResponse(
            {"error": "DEPENDENCY_UNAVAILABLE", "message": "Try again within the join window"},
            status_code=503,
        )
    except Exception as exc:
        structlog.get_logger().error("signaling_failed", error_type=type(exc).__name__)
        return JSONResponse(
            {"error": "SIGNALING_FAILED", "message": "Unable to negotiate call"}, status_code=503
        )
