# Desk · Go

Follow root `AGENTS.md` and the shared backend-engineering skill. Desk owns the public learner-facing HTTP boundary and session admission, not media transport or worker execution.

## Read before implementation

- `docs/samebench-desk/architecture.md`, `docs/samebench-desk/api/README.md` and the feature's API contract.
- `docs/samebench-desk/database.md`, relevant tables in `docs/database/`, and `docs/samebench-desk/api/acceptance.md` for persistence, authorization and acceptance checks.
- `docs/architecture/folder-structure.md` for actual placement. Check the existing directory spelling before creating files.

## Implementation

- Build reusable clients once in `internal/lib/`, share the database pool, configure logging in `internal/observability/logging.go`, and inject dependencies at startup. Put reusable external operations in `internal/service/`; feature-specific logic belongs in `internal/modules/<feature>/service.go`.
- Keep route registration out of handlers in `internal/modules/<feature>/router.go` (`RegisterRoutes`), called from `internal/server/server.go`. Keep decoding, validation and error mapping in `handler.go`. Use the module's own SQL and sqlc configuration to generate repositories. Do not manually edit generated bindings. Keep transactions in the use case when multiple durable effects must succeed together.
- Use Desk's `{status, message, data}` response envelope and stable error codes. Preserve direct storage/signaling protocols and redirects rather than wrapping their wire formats. Match the owning route contract.
- Derive scope from verified authentication, never a submitted account ID. Resolve resources inside that scope and follow the documented cross-account denial behavior. Keep authenticated account-linking intent separate; email equality is not identity proof. Do not reset trials during login or linking.
- Validate and pin uploaded objects before scheduling ingestion; recheck authorization/revision in the commit transaction. Create one job and outbox event per accepted revision; preserve active availability on replacement.
- Use the dedicated admission query for cross-table facts and let the service decide eligibility. Preserve idempotency, the account active slot and original budget. Keep plan/entitlement, authorization and business rules out of client code. Issue grants only as documented and recover failed grant issuance safely.
- Return authorized study results independently of archive/analysis readiness. Read only fields owned by Desk or exposed through agreed contracts.

## Verify

From the Go module root, use configured tooling: gofmt on changed files, `go vet ./...`, `go test ./...` and `go build ./...` when available. Regenerate sqlc bindings after query/schema changes. Test authenticated isolation, input rejection and relevant concurrent/idempotent transactions, including a duplicate source completion or Join where applicable. Use an isolated real PostgreSQL instance for transaction/trigger behavior; report mocks as such.
