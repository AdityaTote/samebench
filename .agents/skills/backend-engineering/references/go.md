# Go

## Build from the outside in

For new HTTP applications keep process startup in `cmd/`, private packages in `internal/` and feature code in `internal/modules/<feature>/`. Respect an existing layout. Add files when there is code to own.

1. Configure shared database pools in `database/`, logging/tracing/metrics in `internal/observability/` (e.g., `logging.go`), and external clients in the application-wide `lib/`. Put reusable operations over clients in `service/`. Initialize each resource once at startup and close it on shutdown or partial startup failure.
2. Assemble each substantial feature in `module.go`. Its `NewModule` accepts only the shared resources it needs, creates the query set, injects that into the business service and injects the service into the handler. Return only what callers use. For a single handler, wire it directly.
3. Keep route registration in a dedicated `router.go` per module (exposing `RegisterRoutes`) rather than inside `handler.go`, and mount each module's router in the server package. Keep global middleware under `middleware/` and feature-only checks in the module. A handler that only calls a service should receive that service alone.
4. Put request decoding and responses in `handler.go`, business decisions in `service.go`, wire types in `models.go` and error definitions and mappings in `error.go`. Separate complex validation only when it needs its own tests. Share response formatting across modules.

## Types, errors and concurrency

- Prefer named structs and meaningful identifier types. Keep `any` at genuinely dynamic boundaries and narrow it there.
- Return concrete values from constructors. Define an interface in the consuming package for the exact operations needed by alternate implementations or an isolated test. A caller reading one record needs one method, even if the generated store exposes fifty.
- Return typed results and errors. Wrap a cause with operation context via `fmt.Errorf("load order: %w", err)`. Use `errors.Is` for stable sentinel errors and `errors.As` for structured details. Keep HTTP status and safe messages at the handler boundary.
- Take `ctx context.Context` first for cancellable operations. Carry the incoming deadline into SQL, broker and provider calls. Give background work its own bounded lifecycle. Identify who cancels and joins every goroutine and closes each channel. Bound fan-out and check shared state under the race detector.

## PostgreSQL with sqlc

Use pgxpool with pgx/v5 for new PostgreSQL work. Give each feature its own `sqlc.yaml`, handwritten `repository/queries/*.sql` and generated `repository/` package. Resolve the same authoritative schema or migrations from each config. Set `omit_unused_structs: true` when generating against a shared schema. Keep clients in the global integration package.

Write queries for the feature's use case. A cross-table read can supply facts to a single policy decision. Keep generated row types local and map to public models where fields or exposure differ. Inject generated queries directly. Add handwritten code only for behaviour the generator doesn't provide.

For atomic changes, begin the transaction in the use case, arrange rollback, bind every participating query set with `WithTx(tx)` or its generated equivalent, then check commit before returning success. A pool-bound query inside that sequence escapes the transaction.

Regenerate each affected module from its directory with `sqlc generate -f sqlc.yaml` or the project command. After a shared schema change, check all consumers. Review the generated diff and fix SQL or configuration at the source.
