# Index database access

[Index](README.md) / [Shared model](../database/README.md) / [Master schema](../database/schema.sql)

Lock the source, revision and job in a consistent order. Verify the current target and the worker lease before each batch commit and publication. These are application responsibilities. Provision database grants separately.

| Object | Index responsibility |
| --- | --- |
| [`users`](../database/tables/users.md) | Verify the current workspace owner is eligible. |
| [`workspaces`](../database/tables/workspaces.md) | Check that the workspace is live before claiming or publishing. |
| [`sources`](../database/tables/sources.md) | Check the target pointer and switch active_version only at publication. |
| [`source_versions`](../database/tables/source_versions.md) | Read inline or object-backed pastes and other pinned inputs and write detection, coverage, profile, manifest and lifecycle state. |
| [`ingestion_jobs`](../database/tables/ingestion_jobs.md) | Claim, renew, retry, cancel or complete work. |
| [`ingestion_checkpoints`](../database/tables/ingestion_checkpoints.md) | Persist and reuse accepted batches scoped to the same manifest. |
| [`chunks`](../database/tables/chunks.md) | Stage validated evidence with its vector and location. Verify the complete set. |
| [`usage_events`](../database/tables/usage_events.md) | Record actual extraction, embedding and storage measurements. |
| [`worker_failures`](../database/tables/worker_failures.md) | Commit safe diagnostics for an invalid delivery without a trusted job. Keep ordinary failures on the job. |
| [`outbox_events`](../database/tables/outbox_events.md) | Enqueue publication notices and delayed retries. Preserve correlation and update the job’s `last_event_id` with each work dispatch. |

[All tables](../database/01-table-map.md) · [Claims and retries](../database/04-worker-reliability.md)
