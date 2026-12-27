# Samebench folder structure

Use this blueprint to place code in the monorepo. Each tree starts at the service root. The trees describe the target layout and omit empty Python package markers. Keep wire formats, database definitions and business rules in their [owning contracts](../contracts.md).

| Service | Process entry point | Responsibility |
| --- | --- | --- |
| [Desk](#desk) | `desk/cmd/main.go` | Go HTTP API for accounts, workspaces, sources, session admission and results |
| [Index](#index) | `index/src/main.py` | FastAPI operations server with an ingestion worker |
| [Recall](#recall) | `recall/src/main.py` | FastAPI operations server with a post-call worker |
| [Tutor](#tutor) | `tutor/src/main.py` | HTTP and WebSocket server with an isolated voice agent per call |

## Monorepo

```text
samebench/
├── AGENTS.md
├── .agents/
│   └── skills/
│       └── backend-engineering/
├── docs/
│   ├── README.md
│   ├── architecture.md
│   ├── architecture/
│   │   └── folder-structure.md
│   ├── contracts.md
│   ├── database/
│   ├── samebench-desk/
│   ├── samebench-index/
│   ├── samebench-recall/
│   ├── samebench-tutor/
│   └── worker-operations.md
├── desk/
├── index/
├── recall/
├── tutor/
├── compose.yaml
└── .gitignore
```

Keep project decisions in `AGENTS.md` and reusable engineering practices in the skill. The [architecture overview](../architecture.md) describes how the services interact. All four use a single PostgreSQL migration history. The [database reference](../database/README.md) records schema and ownership.

## Desk

[Desk architecture](../samebench-desk/architecture.md) · [HTTP API](../samebench-desk/api/README.md)

The Go server creates the shared pool and clients, wires each module and registers its handlers. On shutdown it stops accepting requests, drains handlers and background work within a deadline, then closes clients and the pool.

```text
desk/
├── cmd/
│   └── main.go
├── internal/
│   ├── config/
│   │   └── config.go
│   ├── database/
│   │   └── pool.go
│   ├── lib/
│   │   ├── oauth.go
│   │   ├── rabbitmq.go
│   │   └── storage.go
│   ├── middleware/
│   │   ├── auth.go
│   │   └── request_id.go
│   ├── observability/
│   │   └── logging.go
│   ├── modules/
│   │   ├── auth/
│   │   ├── profile/
│   │   ├── workspaces/
│   │   ├── sources/
│   │   ├── sessions/
│   │   │   ├── module.go
│   │   │   ├── router.go
│   │   │   ├── handler.go
│   │   │   ├── service.go
│   │   │   ├── models.go
│   │   │   ├── error.go
│   │   │   ├── service_test.go
│   │   │   ├── sqlc.yaml
│   │   │   └── repository/
│   │   │       ├── queries/
│   │   │       │   ├── admission.sql
│   │   │       │   └── sessions.sql
│   │   │       ├── db.go
│   │   │       ├── models.go
│   │   │       ├── admission.sql.go
│   │   │       └── sessions.sql.go
│   │   ├── results/
│   │   └── usage/
│   ├── server/
│   │   ├── server.go
│   │   └── router.go
│   ├── service/
│   │   ├── outbox.go
│   │   └── storage.go
│   └── utils/
│       └── response.go
├── .env.example
├── go.mod
└── go.sum
```

**Directory spelling.** This blueprint follows the written `internal/` convention. If the checkout already uses `internals/`, keep the existing spelling consistently until a deliberate rename. Never maintain both trees.

**Read the expanded sessions module as the pattern for the other features.** Individual filenames are proposed. Add files only for responsibilities the feature actually has.

| Location | What belongs here |
| --- | --- |
| `internal/lib/` | Construct reusable external clients once during startup. |
| `internal/observability/` | Configure structured logging (`logging.go`), tracing and metrics shared across the process. |
| `internal/service/` | Implement operations used across features, such as signing an upload or relaying committed events. |
| `modules/<feature>/module.go` | Inject the pool and required clients into queries, business service and handler. |
| `modules/<feature>/router.go` | Register module routes and route-level middleware via `RegisterRoutes`; called from `internal/server/server.go`. |
| `handler.go`, `models.go`, `error.go` | Decode requests, define wire types and map failures to safe Desk responses. Keep route registration in `router.go`. |
| `modules/<feature>/service.go` | Enforce ownership, business decisions and transactions. For Join, use admission facts to decide eligibility. |
| `sqlc.yaml` and `repository/queries/` | Configure sqlc per module and write SQL here. Regenerate the Go files under `repository/` from the shared schema. |

## Index

[Index architecture](../samebench-index/architecture.md) · [Source routing](../samebench-index/acquisition.md) · [Publication](../samebench-index/publication.md)

One FastAPI process owns the operations server and the ingestion worker. Follow the [worker lifecycle](#worker-lifecycle) for startup and shutdown.

```text
index/
├── src/
│   ├── main.py
│   ├── config.py
│   ├── api/
│   │   ├── main.py
│   │   ├── lifespan.py
│   │   ├── dependency.py
│   │   ├── middleware.py
│   │   └── modules/
│   │       ├── router.py
│   │       └── operations/
│   │           └── handler.py
│   ├── core/
│   │   ├── http.py
│   │   ├── rabbitmq.py
│   │   └── storage.py
│   ├── database/
│   │   └── pool.py
│   └── worker/
│       ├── main.py
│       ├── handler.py
│       ├── service.py
│       ├── repository.py
│       ├── utils.py
│       ├── schema.py
│       ├── error.py
│       ├── extraction/
│       │   ├── router.py
│       │   ├── schema.py
│       │   ├── audio.py
│       │   ├── document.py
│       │   ├── image.py
│       │   ├── web.py
│       │   └── youtube.py
│       └── indexing/
│           ├── repository.py
│           ├── chunk.py
│           ├── embed.py
│           └── normalize.py
├── tests/
│   ├── integration/
│   └── unit/
├── README.md
├── config/
│   └── config.toml
├── pyproject.toml
├── uv.lock
├── .env.example
└── .gitignore
```

1. **Receive.** `worker/main.py` supervises intake. `worker/handler.py` validates the delivery and uses `worker/repository.py` to claim the authorized revision. It hands the claim to `worker/service.py` and acknowledges the delivery after durable disposition.
2. **Extract.** `extraction/router.py` selects an extractor. Preserve source, revision, section and available page or time offsets in `extraction/schema.py`. Route pasted text and Markdown through the text path and uploaded video through timed media processing. Add dedicated `text.py` or `video.py` modules when those paths need independent logic.
3. **Index.** Run `normalize.py`, `chunk.py` and `embed.py` in order. Keep semantic splitting and recursive fallback together. Run expensive parsing and OCR outside the HTTP event loop.
4. **Publish.** `indexing/repository.py` writes validated chunks only for the current authorized revision. Commit publication and job status on the same database connection before acknowledging success.

Index document embeddings and Tutor query embeddings must use the same [retrieval profile](../samebench-index/processing.md). V1 uses local multilingual E5 Base with 768 dimensions.

## Recall

[Recall architecture](../samebench-recall/architecture.md) · [Outputs](../samebench-recall/outputs.md) · [Memory](../samebench-recall/memory.md)

One FastAPI process owns the operations server, the completion consumer and bounded task consumers. Follow the [worker lifecycle](#worker-lifecycle) for startup and shutdown.

```text
recall/
├── src/
│   ├── main.py
│   ├── config.py
│   ├── api/
│   │   ├── main.py
│   │   ├── lifespan.py
│   │   ├── dependency.py
│   │   ├── middleware.py
│   │   └── modules/
│   │       ├── router.py
│   │       └── operations/
│   │           └── handler.py
│   ├── core/
│   │   ├── http.py
│   │   ├── rabbitmq.py
│   │   └── storage.py
│   ├── database/
│   │   └── pool.py
│   └── worker/
│       ├── main.py
│       ├── consumer.py
│       ├── service.py
│       ├── repository.py
│       ├── schema.py
│       ├── error.py
│       ├── outbox.py
│       └── tasks/
│           ├── archive_transcript/
│           │   ├── service.py
│           │   └── repository.py
│           ├── learning_analysis/
│           │   ├── service.py
│           │   ├── repository.py
│           │   ├── schema.py
│           │   └── prompt.md
│           └── study_report/
│               ├── service.py
│               ├── repository.py
│               ├── schema.py
│               └── prompt.md
├── tests/
│   ├── integration/
│   └── unit/
├── README.md
├── config/
│   └── config.toml
├── pyproject.toml
├── uv.lock
├── .env.example
└── .gitignore
```

**Scheduling.** `worker/consumer.py` receives the completion event. `worker/service.py` verifies that the session ended with sealed, confirmed dialogue. It schedules missing jobs and their dispatch records in one transaction. `worker/outbox.py` publishes committed work. On task delivery, the service claims and runs only that job.

| Folder under `src/worker/tasks/` | Contract task type | Responsibility |
| --- | --- | --- |
| `archive_transcript/` | `archive_transcript` | Verify the private S3 archive before saving its location. Keep the original turns. |
| `study_report/` | `conversation_synthesis` | Write learner-facing notes and preserve a learner-edited session title. |
| `learning_analysis/` | `learning_analysis` | Update Markdown teaching memory only if the evidence is still current. |

Map the task type to its handler in the worker service. Each task reads finalized turns independently. A storage failure can retry while a completed study report remains available.

## Tutor

[Tutor architecture](../samebench-tutor/architecture.md) · [Signaling](../samebench-tutor/api.md) · [Voice pipeline](../samebench-tutor/pipeline.md)

FastAPI owns HTTP and incoming WebSocket connections. WebRTC carries browser media. Tutor creates one Pipecat pipeline per admitted call and has no `worker/` package.

```text
tutor/
├── src/
│   ├── main.py
│   ├── config.py
│   ├── api/
│   │   ├── main.py
│   │   ├── lifespan.py
│   │   ├── dependency.py
│   │   ├── middleware.py
│   │   └── modules/
│   │       ├── router.py
│   │       ├── operations/
│   │       │   └── handler.py
│   │       └── signaling/
│   │           ├── handler.py
│   │           ├── websocket.py
│   │           ├── service.py
│   │           ├── schema.py
│   │           └── error.py
│   ├── core/
│   │   ├── http.py
│   │   └── rabbitmq.py
│   ├── database/
│   │   └── pool.py
│   └── agent/
│       ├── main.py
│       ├── schema.py
│       ├── session/
│       │   ├── service.py
│       │   ├── repository.py
│       │   ├── outbox.py
│       │   └── transcript.py
│       ├── transports/
│       │   └── webrtc.py
│       ├── pipelines/
│       │   ├── turns.py
│       │   └── voice.py
│       ├── processors/
│       │   ├── citations.py
│       │   ├── context.py
│       │   ├── language.py
│       │   └── speech.py
│       ├── providers/
│       │   ├── llm.py
│       │   ├── stt.py
│       │   └── tts.py
│       ├── tools/
│       │   └── retrieve_knowledge.py
│       ├── retrieval/
│       │   ├── service.py
│       │   └── repository.py
│       ├── prompts/
│       │   ├── builder.py
│       │   └── teacher.md
│       └── observers.py
├── tests/
│   ├── integration/
│   └── unit/
├── README.md
├── config/
│   └── config.toml
├── pyproject.toml
├── uv.lock
├── .env.example
└── .gitignore
```

| Location under `src/` | Responsibility |
| --- | --- |
| `api/lifespan.py` | Open shared clients and the database pool. Own the active-call registry and cleanup. |
| `api/modules/signaling/` | Handle HTTP in `handler.py` and incoming WebSockets in `websocket.py`. Use one service for verified session identity. Keep exact message shapes in the signaling contract. |
| `agent/main.py` and `agent/session/` | Create or resume an isolated call. Track connected time, the session lease and confirmed playback. |
| `agent/transports/` and `agent/pipelines/` | Bind WebRTC media, assemble Pipecat, detect turns and cancel interrupted output. |
| `agent/providers/` | Own outbound STT and TTS WebSockets and the streamed model response over SSE. Keep mutable streams per call. |
| `agent/processors/` | Keep related frames with their processor. Handle language, context, citations and speech normalization. Add response validation if cancellation tests expose stale output. |
| `agent/tools/` and `agent/retrieval/` | Validate tool arguments and search only authorized current sources. Preserve provenance and speak citations on request. |
| `agent/prompts/` and `agent/observers.py` | Assemble stable Markdown instructions and measure timing without exporting private dialogue. |

**Shutdown.** Stop admitting calls, mark the service unready and drain active sessions within a deadline. A temporary disconnect preserves the session. On final closure, commit duration, confirmed dialogue, usage and the completion event together. Release remaining streams and close shared resources last.

## Worker lifecycle

Index and Recall each have **one process entry point**. The two services run independently. Within each process, HTTP and the worker share the same runtime.

| Step | Owner | Action |
| --- | --- | --- |
| 1. Launch | `src/main.py` | Start Uvicorn once. |
| 2. Assemble | `src/api/main.py` | Register the FastAPI lifespan, middleware and module router. |
| 3. Initialize | `src/api/lifespan.py` | Open the pool and clients once. Construct the worker and store the typed runtime in `app.state.runtime`. |
| 4. Subscribe | `src/worker/main.py` | Start bounded consumers and return control so HTTP can serve. This file defines the worker class. |
| 5. Observe | `src/api/dependency.py` | Read the same runtime for authenticated `/health`, `/ready` and `/metrics` handlers. |
| 6. Drain | `src/api/lifespan.py` | Mark unready, stop intake, drain with a deadline, cancel and join unfinished tasks, then close clients. |

A worker must remain safe to stop after partial startup. Broker loss pauses intake and clears readiness. Keep liveness independent of the broker. Acknowledge only after a durable result or retry handoff. Persist exhausted failures in PostgreSQL for controlled replay. See [worker operations](../worker-operations.md).

Use one Uvicorn process per worker replica. Each additional server process initializes its own worker and application state.

## Placement rules

- Each Python service owns its `pyproject.toml`, `uv.lock`, tests and configuration. Keep local `.env` and `.venv/` out of version control.
- Keep shared Python integrations in that service’s `src/core/` and the pool in `src/database/`. Use typed parameters outside the FastAPI layer. Never import another service’s `src`.
- Put HTTP decorators in handlers, business decisions in services, SQL in repositories and feature-specific types in `schema.py`. Keep helpers with their owner until multiple callers need them.
- When a service boundary changes, update this guide and the corresponding contract. Verify the handoff, downstream result and a recovery case.
