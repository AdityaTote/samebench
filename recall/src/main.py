"""Single-process Uvicorn entry point for Samebench Recall."""

from __future__ import annotations

import uvicorn

from src.api.main import create_app
from src.config import get_settings


def main() -> None:
    settings = get_settings()
    app = create_app()
    uvicorn.run(
        app,
        host=settings.ops_host,
        port=settings.ops_port,
        log_config=None,
        access_log=False,
        workers=1,
    )


if __name__ == "__main__":
    main()
