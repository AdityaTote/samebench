# syntax=docker/dockerfile:1
FROM ghcr.io/astral-sh/uv:0.10.12 AS uv
FROM python:3.12-slim-bookworm AS build
ENV UV_PYTHON_DOWNLOADS=never UV_LINK_MODE=copy
WORKDIR /app
COPY --from=uv /uv /usr/local/bin/uv
COPY shared/e5 /shared/e5
COPY index/pyproject.toml index/uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv uv sync --locked --no-dev --no-install-project --extra documents --extra pdf --extra semantic --extra browser --extra media

FROM python:3.12-slim-bookworm
ENV PATH="/app/.venv/bin:${PATH}" PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends \
    bubblewrap tesseract-ocr tesseract-ocr-eng tesseract-ocr-hin tesseract-ocr-mar \
    tesseract-ocr-osd libreoffice-writer libreoffice-impress ffmpeg \
    libglib2.0-0 libgl1 ca-certificates fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*
COPY --from=build /app/.venv ./.venv
RUN apt-get update && apt-get install -y --no-install-recommends libatomic1 \
    && python -m playwright install-deps chromium \
    && rm -rf /var/lib/apt/lists/*
COPY index/src ./src
COPY index/config/config.toml ./config/config.toml
USER 10001:10001
CMD ["uvicorn", "src.main:app", "--host", "127.0.0.1", "--port", "8081", "--no-access-log"]
