"""Top-level FastAPI router aggregating private Recall operations routes."""

from __future__ import annotations

from fastapi import APIRouter

from src.api.modules.operations.handler import router as operations_router

api_router = APIRouter()
api_router.include_router(operations_router)
