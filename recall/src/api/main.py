"""FastAPI application factory with docs and schema disabled."""

from __future__ import annotations

from fastapi import FastAPI

from src.api.lifespan import lifespan
from src.api.middleware import NoStoreMiddleware
from src.api.modules.router import api_router


def create_app() -> FastAPI:
    app = FastAPI(
        title="Samebench Recall Operations",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=lifespan,
    )
    app.add_middleware(NoStoreMiddleware)
    app.include_router(api_router)
    return app
