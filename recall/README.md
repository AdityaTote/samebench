# Samebench Recall

Post-call Python worker for Samebench. Consumes `session.completed.v1` events from RabbitMQ, schedules three independently recoverable `post_call_jobs`, archives finalized transcripts to private S3, generates learner-facing study reports, and merges evidence-backed Markdown teaching memory.

## Process model

One Uvicorn process runs the FastAPI operations server (`GET /health`, `GET /ready`, `GET /metrics` with Bearer scope auth) alongside the completion consumer, bounded task consumers, scoped outbox relay (`event_type = 'recall.task'`), and expired-lease reaper.

## Layout

- `src/api/` — FastAPI lifespan, constant-time Bearer scope auth, `/health`, `/ready`, `/metrics`.
- `src/core/` — shared `httpx`, Sarvam/OpenAI-compatible `LLMClient`, `RabbitMQClient`, `S3StorageClient`.
- `src/observability/` — structured logging (`logging.py`) and Prometheus metrics (`metrics.py`).
- `src/service/llm.py` — root `LLMService` wrapping the lifespan-owned `LLMClient` for structured JSON calls.
- `src/database/pool.py` — shared `asyncpg` pool.
- `src/worker/delivery/` — `consumer.py`, `handler.py`, `outbox.py`, `reaper.py`.
- `src/worker/execution/` — `service.py` (lease renewal, semaphores, outcome settlement), `repository.py`.
- `src/worker/tasks/` — independent `archive_transcript/`, `study_report/`, and `learning_analysis/` tasks.

## Setup

```bash
cd recall
cp .env.example .env
uv sync
```

Edit `config/config.toml` for application limits and independent study-report synthesis and learning-analysis model names, reasoning, temperature and token limits. Keep deployment credentials in `.env`. Environment variables override file settings.

## Run

```bash
uv run python -m src.main
```

## Checks

```bash
uv run ruff check .
uv run ruff format --check .
uv run pyright
uv run pytest
```

Integration tests (requires running Compose dependencies from the repo root):

```bash
RECALL_INTEGRATION=1 uv run pytest -m integration -v
```
