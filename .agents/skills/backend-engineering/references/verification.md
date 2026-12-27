# Verification and local development

## Turn the requirement into a check

For each changed behaviour specify input, expected external effect, and an observable failure that must leave state unchanged. For a defect reproduce it before editing when possible. Anchor expected results in the approved contract. A passing suite can still miss the reported defect.

- **Component** — exercise the real handler, policy, parser or processor with representative typed data. Include the relevant rejection or boundary case. Test observable results over private call order.
- **Integration** — exercise the real database, broker, file storage or provider in an isolated environment. Check persisted state and rollback. Use fixtures to test both sides of a versioned contract.
- **End to end** — start at the public entry point, run the normal application code through every affected stage and retrieve the final result as the caller. A successful enqueue proves acceptance only. Use an authorized test account and disposable resources.
- **Failure** — choose the most expensive plausible fault. Examples include concurrent duplicate requests, cancellation after a write, a crash before acknowledgement or a rejected provider result. Verify recovery and absence of duplicate effects.

Prioritize component and full workflow coverage. Keep fakes inside tests for narrowly controlled failures. Label simulated boundaries. Reserve live, chargeable or destructive operations for an authorized test environment. When access is missing, complete the production path, run independent checks and identify the exact remaining gap.

## Compose

Use the existing Compose project or define only the dependencies required by the task when local infrastructure is requested. Allow running application code on the host against containers or running the whole stack. Preserve the same entry points, migrations and adapters across environments.

Validate with `docker compose config --quiet`. Use a unique project name and isolated credentials, networks, volumes, ports and storage prefixes. Check for explicit container names, bind mounts and external volumes before starting. Bind developer-only ports to loopback. Wait for real health checks or bounded readiness probes, apply migrations and load disposable fixtures. Exercise the workflow, inspect sanitized failures and clean up only resources created for this run. Preserve existing volumes.

## Run relevant checks

Prefer the repository's own scripts and pinned tools. Check command availability and run from the owning module. Inspect failures and rerun after fixes.

| Change | Default checks when configured |
|---|---|
| Go | Format touched files with `gofmt`, then `go vet ./...`, `go test ./...` and `go build ./...`. Run `go test -race` on affected concurrent packages when supported. |
| Python | Use the locked environment. Run `uv run ruff check .`, `uv run ruff format --check .`, `uv run pyright` and `uv run pytest`. |
| SQL or events | Regenerate affected bindings, review drift, run integration and compatibility tests. |
| Provider or prompt | Verify packaged assets, run the relevant evaluation cases and distinguish live checks from recorded inputs. |

## Resolve a failing test

Compare the assertion, actual result and approved requirement. Fix the implementation if it violates the contract. Correct a stale assertion only with independent evidence and preserve equivalent coverage. Repair an invalid fixture or environment at its source. If the intended behaviour remains ambiguous, surface the smallest decision needed and continue other checks.

Never disable checks, hardcode expected responses or change business behaviour to obtain green output. Record pre-existing failures separately. End with an evidence-based verdict for each affected workflow.
