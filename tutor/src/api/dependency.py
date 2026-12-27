from fastapi import Request

from src.api.lifespan import Runtime


def runtime(request: Request) -> Runtime:
    return request.app.state.runtime
