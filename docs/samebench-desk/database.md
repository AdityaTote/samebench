# Desk database access

[Desk](README.md) / [Shared model](../database/README.md) / [Master schema](../database/schema.sql)

Always derive ownership from the login. Keep user IDs, budgets, memory and processing state out of writable client fields. These are application responsibilities. Provision database grants separately.

| Object | Desk responsibility |
| --- | --- |
| [`users`](../database/tables/users.md) | Create accounts and verify access and deletion state. |
| [`auth_identities`](../database/tables/auth_identities.md) | Link verified Google subjects to accounts only with explicit proof. |
| [`auth_sessions`](../database/tables/auth_sessions.md) | Issue, rotate, check and revoke device credentials. |
| [`oauth_transactions`](../database/tables/oauth_transactions.md) | Create and atomically consume short-lived Google sign-in and account-linking transactions. |
| [`idempotency_keys`](../database/tables/idempotency_keys.md) | Commit scoped request fingerprints and result references with creation. |
| [`user_profiles`](../database/tables/user_profiles.md) | Apply editable settings and verified avatar metadata. Set or clear onboarding completion independently of preferences. Protect memory fields. |
| [`plans`](../database/tables/plans.md) | Read access terms. Plan administration controls changes. |
| [`user_entitlements`](../database/tables/user_entitlements.md) | Assign access once and read time. The trigger manages the active slot and settled seconds. |
| [`workspaces`](../database/tables/workspaces.md) | Create, edit and soft-delete workspaces under the authenticated account. |
| [`sources`](../database/tables/sources.md) | Register and rename resources, advance the target or remove the source. |
| [`source_versions`](../database/tables/source_versions.md) | Pin the profile, reserve a revision, persist inline text or verify a private object, and accept inputs. |
| [`ingestion_jobs`](../database/tables/ingestion_jobs.md) | Schedule one job per accepted revision and read progress. |
| [`source_catalog`](../database/views/source_catalog.md) | Show target progress and check searchability at Join. |
| [`sessions`](../database/tables/sessions.md) | Admit once, record and rotate grants, and reconcile abandoned setup. Stamp learner title edits when supported. |
| [`post_call_jobs`](../database/tables/post_call_jobs.md) | Read each task to derive overall progress. |
| [`transcript_turns`](../database/tables/transcript_turns.md) | Serve authorized finalized dialogue. |
| [`transcripts`](../database/tables/transcripts.md) | Locate and verify the private archive when needed. |
| [`session_artifacts`](../database/tables/session_artifacts.md) | Serve published reports for the owner. |
| [`usage_events`](../database/tables/usage_events.md) | Read authorized usage and record observed measurements where applicable. |
| [`outbox_events`](../database/tables/outbox_events.md) | Enqueue ingestion atomically with acceptance. |

[All tables](../database/01-table-map.md) · [Claims and retries](../database/04-worker-reliability.md)
