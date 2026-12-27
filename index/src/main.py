from fastapi import FastAPI

from src.api.lifespan import lifespan
from src.api.modules.operations.handler import router

app = FastAPI(
    lifespan=lifespan,
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
    redirect_slashes=False,
)
app.include_router(router)
