# Tutor database access

[Tutor](README.md) / [Shared model](../database/README.md) / [Master schema](../database/schema.sql)

Only the current peer can advance a call. Keep the final playback boundary, duration, closure and event consistent in one transaction. These are application responsibilities. Provision database grants separately.

| Object | Tutor responsibility |
| --- | --- |
| [`users`](../database/tables/users.md) | Recheck account eligibility when admitting the peer. |
| [`user_entitlements`](../database/tables/user_entitlements.md) | Verify the current claim. Closure settles usage through the trigger. |
| [`user_profiles`](../database/tables/user_profiles.md) | Read preferences and guard approved changes to general memory. |
| [`workspaces`](../database/tables/workspaces.md) | Read objectives and instructions within the admitted scope. |
| [`workspace_memory`](../database/tables/workspace_memory.md) | Load the teaching handoff and apply verified corrections with revision checks. |
| [`sessions`](../database/tables/sessions.md) | Consume the grant, acquire and renew ownership, guard writes by generation, track whole seconds and the millisecond remainder across reconnects and seal the call. |
| [`session_memory`](../database/tables/session_memory.md) | Write the Markdown checkpoint and recover at through_seq. |
| [`source_catalog`](../database/views/source_catalog.md) | Check latest progress and usable editions during the call. |
| [`visible_chunks`](../database/views/visible_chunks.md) | Read published passages under the authorized workspace and embedding profile. |
| [`transcript_turns`](../database/tables/transcript_turns.md) | Persist ordered speech and interruptions. Finalize under the session lock. |
| [`usage_events`](../database/tables/usage_events.md) | Insert one settled voice duration per session. Meter speech, model and query embeddings separately. |
| [`outbox_events`](../database/tables/outbox_events.md) | Commit completion alongside the terminal state. |

[All tables](../database/01-table-map.md) · [Claims and retries](../database/04-worker-reliability.md)
