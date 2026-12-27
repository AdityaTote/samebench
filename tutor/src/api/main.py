from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from src.api.lifespan import lifespan
from src.api.modules.operations.handler import router as operations
from src.api.modules.signaling.handler import router as signaling
from src.config import CorsSettings


def create_app() -> FastAPI:
    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=CorsSettings().cors_allowed_origins,  # pyright: ignore[reportCallIssue]
        allow_methods=["POST"],
        allow_headers=["Authorization", "Content-Type"],
    )

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_request: Request, _exc: RequestValidationError) -> JSONResponse:
        return JSONResponse(
            {"error": "INVALID_REQUEST", "message": "Invalid request"}, status_code=422
        )

    app.include_router(operations)
    app.include_router(signaling)
    return app
