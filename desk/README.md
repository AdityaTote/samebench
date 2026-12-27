# Samebench Desk

Desk is the Go HTTP API for Samebench. It owns authentication, profiles, workspaces, source registration, session admission/voice grants, results, and usage reads. It runs on `chi/v5` + `net/http.Server`, `pgx/v5` + `sqlc` (PostgreSQL + pgvector), private S3, and RabbitMQ (`amqp091-go`).

## Source of truth

- [Desk architecture](../docs/samebench-desk/architecture.md)
- [API reference (38 routes)](../docs/samebench-desk/api/README.md)
- [Desk database access](../docs/samebench-desk/database.md)
- [Folder structure](../docs/folder-structure.md)

## Structure

```text
desk/
├── cmd/desk/main.go               # Process entry point, server & background workers
├── internal/
│   ├── config/                    # Typed env configuration and validation
│   ├── database/                  # Shared pgxpool lifecycle
│   ├── lib/                       # OAuth, RabbitMQ, S3, and token signing clients
│   ├── middleware/                # Request ID, logging, recovery, CORS, Origin, auth
│   ├── observability/logging.go   # Structured slog logger (text in dev, JSON otherwise)
│   ├── modules/                   # health, auth, profile, workspaces, sources, sessions, results, usage
│   │   └── <feature>/             # module.go, router.go, handler.go, service.go, models.go, error.go, sqlc.yaml, repository/
│   ├── server/                    # Chi router assembly and net/http server config
│   ├── service/                   # Idempotency helper, outbox relay, abandoned-setup reaper
│   └── utils/                     # Envelope, strict JSON decode, cursors, hashing, MIME helpers
├── .env.example
├── Makefile
├── go.mod
└── go.sum
```

Each module registers its own routes in `router.go` (`<module>.RegisterRoutes`), called from `internal/server/server.go`. Background goroutines in `cmd/desk/main.go` run the outbox relay (publishing `source.ingestion.v1` to `samebench.work` → `ingest.work.v1` with broker confirms) and the abandoned `connecting` setup reaper.

## Prerequisites

- Go 1.27+
- `sqlc` (only needed when editing SQL queries or migrations)
- Docker & Docker Compose (for local PostgreSQL + pgvector, RabbitMQ, and S3-compatible VersityGW)
- `psql` (to apply migrations locally)

## Local setup

1. Start local dependencies from the repository root:

   ```bash
   docker compose up -d --wait
   ```

2. Apply the up sections of the shared migrations (from the repository root):

   ```bash
   for f in migrations/*.sql; do
     awk '/^-- migrate:down/{exit} {print}' "$f" | \
       psql "postgres://samebench:samebench_dev@127.0.0.1:5432/samebench?sslmode=disable" -v ON_ERROR_STOP=1
   done
   ```

3. Configure environment variables inside `desk/`:

   ```bash
   cp .env.example .env
   ```

   Set at least:
   - `ACCESS_TOKEN_SECRET` and `AVATAR_RECEIPT_SECRET` (32+ byte random strings)
   - For local HTTP + Compose: `COOKIE_SECURE=false`, `AWS_S3_ENDPOINT=http://127.0.0.1:9000`, `AWS_S3_USE_PATH_STYLE=true`
   - Optional: `LOG_LEVEL=info` (`debug`, `info`, `warn`, `error`) and Google OAuth credentials (`GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`)

4. Run Desk:

   ```bash
   make run
   ```

## Common commands

Run from `desk/`:

```bash
make help               # List all targets
make run                # Start Desk HTTP server
make build              # Compile binary to bin/desk
make fmt                # Run gofmt on cmd and internal
make vet                # Run go vet ./...
make test               # Run unit tests with -race
make test-integration   # Run live integration tests (requires Compose + migrated DB)
make sqlc               # Regenerate sqlc code across all database modules
make clean              # Remove bin/
```

## Health endpoints

- `GET /api/health` — local process liveness (no dependency checks).
- `GET /api/ready` — bounded PostgreSQL and RabbitMQ readiness check (returns `503` when unavailable).
