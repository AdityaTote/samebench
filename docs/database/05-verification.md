# Implementation and verification checklist

[Overview](README.md) · [Table map](01-table-map.md) · [Previous · Worker reliability](04-worker-reliability.md)

Use this page when preparing a migration, reviewing a pull request or asking an agent to implement a database-backed feature. The checks below are acceptance criteria for a development database.

## Baseline and deployment boundaries

- [schema.sql](schema.sql) defines **23 tables, 248 table columns, two views, the Trial seed and one call trigger**. The script targets an empty database. It does not upgrade an existing installation.
- PostgreSQL must have the pgvector extension available. The script requests `CREATE EXTENSION IF NOT EXISTS vector`. The baseline uses `vector(768)`. Verify both encoders use the [same explicit 768-dimensional profile](../samebench-index/processing.md).
- The SQL includes primary keys, uniqueness, foreign keys, checks and indexes. It omits deployment grants and row-level policies. Set up service access separately and filter each request by the authenticated owner and workspace.
- `updated_at` is application-maintained. Its insert default does not update it on later writes. Use unambiguous timestamps with offsets and distinguish call seconds from transcript milliseconds.
- S3, RabbitMQ, worker heartbeats, scheduling and cleanup live outside PostgreSQL. The baseline includes no Redis dependency, payment gateway or automatic plan renewal.

From `docs/database/`, this command is suitable **only for a fresh disposable database** supplied through the environment.

```sh
psql --set=ON_ERROR_STOP=1 --dbname="$TEST_DATABASE_URL" --file=schema.sql
```

Check the intended database and schema before running it. For an existing deployment, review a separate incremental migration and a rollback plan.

## Confirm the installation

For a dedicated schema, expect 23 base tables and two views. Extra objects can change the counts in a shared schema.

```sql
SELECT table_type, count(*) AS object_count
FROM information_schema.tables
WHERE table_schema = current_schema()
  AND table_type IN ('BASE TABLE', 'VIEW')
GROUP BY table_type
ORDER BY table_type;
```

Verify that the seeded allowance is 1,200 seconds. With the schema owner’s permissions, expect two rows for the same trigger, one for `BEFORE INSERT` and one for `BEFORE UPDATE`.

```sql
SELECT code, voice_limit_seconds FROM plans WHERE code = 'trial';
```

```sql
SELECT trigger_name, action_timing, event_manipulation
FROM information_schema.triggers
WHERE event_object_schema = current_schema()
  AND event_object_table = 'sessions' AND trigger_name = 'call_plan'
ORDER BY event_manipulation;
```

## Exercise the behavior

Use two independent accounts and at least two workspaces under one account. Keep provider calls and broker traffic in an isolated test environment. For competing writes, use separate database connections.

| Test | Action | Expected result |
|---|---|---|
| Identity | Register the same trimmed email with different case. | Unique index rejects the second row. |
| Google link | Link the same provider subject to a second account. | Unique provider pair rejects the duplicate. |
| Owner boundary | Make a session for user A in user B’s workspace. | Composite foreign key rejects the pair. |
| Double admission | Start two calls for the same learner in separate workspaces concurrently. | At most one can claim the slot. |
| Failed setup | Move from connecting to failed without media. | Slot released. Usage stays unchanged. |
| Reconnect | Connect for 45 seconds, go offline for 12 seconds and reconnect for 45 seconds. | The service reports 90 connected seconds. Closing leaves 1,110 seconds on a new Trial plan. |
| Duplicate hangup | Replay the closure and completion message. | Final time stays fixed, the event key is unique and each task has one logical job. |
| Exhausted time | End at exactly 1,200 cumulative seconds, then try another call. | Admission fails. A new login cannot reset the counter. |
| Deferred target | Insert a source without its target version and try to commit. | Commit fails. A complete source/version pair succeeds. |
| Version scope | Insert a chunk for a version under another workspace. | Composite foreign key rejects it. |
| Failed replacement | Publish v1, stage part of v2, then fail v2. | Catalog reports failure for v2. Only v1 appears in retrieval. |
| Stale worker | Let B take a higher lease generation, then submit A’s old result. | Worker guard rejects A’s whole transaction. |
| Deletion race | Remove a source immediately before a late publication. | Both read views exclude it. The worker must refuse republication. |
| Memory format | Save headings, Unicode and lists at all three scopes. | Markdown round-trips as text. Numeric replay and revision guards remain intact. |
| Memory race | Submit two updates using the same expected revision. | One updates the row. The other must reload and reconcile. |
| Archive recovery | Interrupt after S3 upload but before recording metadata. | Retry verifies the existing object and produces one verified archive record. |
| Metering | Send a duplicate measurement and an incompatible unit. | Duplicate key and metric/unit constraints prevent invalid inserts. |
| Broker outage | Stop publication after the business transaction commits. | The pending outbox entry remains durable. Delivery resumes after recovery. |

## Additional acceptance checks

| Test | Expected outcome |
|---|---|
| Concurrent same-key creation and retry after response loss | One resource and one budget. Changed input under the same scope returns 409. A different user cannot read the result. |
| Onboarding, settings overwrite and profile reset | Completion survives preference replacement. Reset clears the marker while preserving trial time and learned notes. |
| Renew and race a Join grant across two Tutor instances | One owner wins. The revoked grant, a second use and an old lease generation all fail. Renewal cannot extend setup or grace. |
| Paste boundaries | 8,192 bytes inline and 8,193 bytes in S3. Test multilingual UTF-8. Reject blank input, both locations, neither location and inline uploads. |
| Embedding integration | Two distinct documents produce two mapped vectors. Query and documents each have 768 finite components and nonzero norm. Reject default-width output, mismatched profiles and foreign workspaces. |
| Duplicate settlement | Two different measurement keys for the same call cannot both record `voice_duration`. A duration without a session fails. |
| Lost ACK after terminal failure | One failed job remains inspectable. Malformed messages without a job produce a sanitized incident. Database outage cannot result in an ACK. |
| Replay after exhaustion | One authorized replay increases the allowed attempt number, keeps correlation, supersedes the prior event ID and leaves previous results intact. |
| Title edit while synthesis runs | A learner rename survives the synthesis commit. The report remains available during an archive retry. |

### Upgrade planning

For a fresh installation derive one shared migration history from the reference. For an existing database, first deploy additive columns and prepare readers. Drain or reconcile live calls and pending deliveries. Preserve historical S3 pastes. Backfill only verified onboarding markers, dispatch identities and terminal failures. Audit duplicate or unscoped voice measurements before enforcing uniqueness. Reconcile older jobs lacking dispatch history before enabling strict claim checks. Establish correlation at the oldest trusted event available.

Identify the actual encoder and formatting of every existing vector. Re-embed unknown or incompatible profiles into a new revision before switching visibility. Validate counts and ownership, then enforce constraints and enable new writers. Keep the previous published revision and compatible readers available for rollback. Test both a fresh install and a staged upgrade before deployment.

## Common implementation mistakes

| Symptom | Inspect first |
|---|---|
| Learner cannot start a call | User status, soft deletion, plan validity, `active_session_id`, remaining seconds and recovery of abandoned calls |
| Document says “ready” but search returns nothing | Workspace and profile filters, source deletion, active pointer, exact staged set and valid query vector |
| Agent refers to unheard explanations | Confirmed playback boundary, interrupted turn and last checkpoint sequence |
| Old notes replace new observations | Guarded revision update and transaction that closes the analysis job |
| An event is published but work never finishes | Mandatory routing result, consumer acknowledgment, matching job attempt, lease expiry and recovery scheduling |

## Review a schema change

1. Find the owner and incoming references in the [table map](01-table-map.md). Check both sides of composite keys and foreign keys added by `ALTER TABLE`.
2. Compare the field dictionary with the SQL and the affected queries. Check defaults, nullability, backfills, uniqueness, old messages and dependent views.
3. Identify the transaction that protects the invariant. A status check alone cannot enforce publication, authorization or recovery.
4. Test the happy path, a stale or duplicate write, another owner’s IDs and failure between external work and commit.
5. Keep the SQL snapshot, diagrams, field dictionaries and worked examples consistent. Record any incompatible migration steps with the change.
