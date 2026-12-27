# Recall database access

[Recall](README.md) / [Shared model](../database/README.md) / [Master schema](../database/schema.sql)

Verify the sealed session, workspace and current lease before committing. Recall can set the title after closure. Terminal status and settled time remain fixed. These are application responsibilities. Provision database grants separately.

| Object | Recall responsibility |
| --- | --- |
| [`users`](../database/tables/users.md) | Verify the learner remains eligible for processing. |
| [`workspaces`](../database/tables/workspaces.md) | Check the live owner before reading or publishing results. |
| [`sessions`](../database/tables/sessions.md) | Check eligibility and write a synthesized title only when `title_edited_at IS NULL` after closure. |
| [`transcript_turns`](../database/tables/transcript_turns.md) | Read final turns in order for all three jobs. |
| [`session_memory`](../database/tables/session_memory.md) | Read the final checkpoint only as optional context. |
| [`sources`](../database/tables/sources.md) | Validate source identity and deletion state for references. |
| [`source_versions`](../database/tables/source_versions.md) | Verify the cited edition and location when producing reports. |
| [`post_call_jobs`](../database/tables/post_call_jobs.md) | Create independent tasks, claim work and settle each outcome. |
| [`transcripts`](../database/tables/transcripts.md) | Record archive metadata after verification. |
| [`session_artifacts`](../database/tables/session_artifacts.md) | Publish validated notes together with the session title. |
| [`workspace_memory`](../database/tables/workspace_memory.md) | Merge notes and learning state under the same revision. |
| [`user_profiles`](../database/tables/user_profiles.md) | Read explicit preferences. Guard justified general notes with memory_revision. |
| [`usage_events`](../database/tables/usage_events.md) | Measure provider and storage consumption with distinct keys for distinct requests. |
| [`worker_failures`](../database/tables/worker_failures.md) | Commit safe diagnostics for an invalid delivery without a trusted job. Keep ordinary failures on the job. |
| [`outbox_events`](../database/tables/outbox_events.md) | Enqueue new tasks and delayed retries. Preserve correlation and update the job’s `last_event_id` with each work dispatch. |

[All tables](../database/01-table-map.md) · [Claims and retries](../database/04-worker-reliability.md)
