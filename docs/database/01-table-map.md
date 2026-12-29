# Table map

[Overview](README.md) · [Relationships](README.md#relationships) · [Full SQL](schema.sql)

Read a row from left to right to find the data you need, who writes it and how to join it. Each table name opens a full field dictionary. The references column lists outgoing foreign keys, including pointers added after table creation.

## Accounts and access

| Table | One row | Writer | References |
|---|---|---|---|
| [`users`](tables/users.md) | One Samebench account | Desk | — |
| [`auth_identities`](tables/auth_identities.md) | One linked Google identity per account | Desk | [`users`](tables/users.md) |
| [`auth_sessions`](tables/auth_sessions.md) | One device login | Desk | [`users`](tables/users.md) |
| [`oauth_transactions`](tables/oauth_transactions.md) | One single-use Google OAuth sign-in or linking transaction | Desk | [`users`](tables/users.md), [`auth_sessions`](tables/auth_sessions.md) |
| [`idempotency_keys`](tables/idempotency_keys.md) | One scoped creation request | Desk | [`users`](tables/users.md) |
| [`user_profiles`](tables/user_profiles.md) | One profile per learner | Desk for onboarding, preferences and avatar, Tutor and Recall for memory | [`users`](tables/users.md) |
| [`plans`](tables/plans.md) | One set of access terms | Schema seed or authorized plan administration | — |
| [`user_entitlements`](tables/user_entitlements.md) | One account’s current plan assignment | Desk assigns access. The call_plan trigger updates the call pointer and time used. | [`users`](tables/users.md), [`plans`](tables/plans.md), [`sessions`](tables/sessions.md) |

## Learning and calls

| Table | One row | Writer | References |
|---|---|---|---|
| [`workspaces`](tables/workspaces.md) | One persistent study space | Desk | [`users`](tables/users.md) |
| [`sessions`](tables/sessions.md) | One voice conversation | Desk creates and admits the call, Tutor records connected seconds and fractional milliseconds and closes it, Recall may fill an unedited title. | [`workspaces`](tables/workspaces.md) |
| [`session_memory`](tables/session_memory.md) | One resumable checkpoint per call | Tutor | [`sessions`](tables/sessions.md) |
| [`workspace_memory`](tables/workspace_memory.md) | One learning record per workspace | Tutor and Recall | [`workspaces`](tables/workspaces.md) |

## Source ingestion and search

| Table | One row | Writer | References |
|---|---|---|---|
| [`sources`](tables/sources.md) | One logical resource in a workspace | Desk creates, replaces and deletes sources. Index switches the active version. | [`workspaces`](tables/workspaces.md), [`source_versions`](tables/source_versions.md) |
| [`source_versions`](tables/source_versions.md) | One pinned input revision | Desk registers input. Index records processing results. | [`sources`](tables/sources.md) |
| [`ingestion_jobs`](tables/ingestion_jobs.md) | One logical job per accepted source version | Desk enqueues. Index and recovery process advance the job. | [`source_versions`](tables/source_versions.md) |
| [`ingestion_checkpoints`](tables/ingestion_checkpoints.md) | One accepted batch within a job, stage and manifest | Index | [`ingestion_jobs`](tables/ingestion_jobs.md) |
| [`chunks`](tables/chunks.md) | One independently searchable passage | Index | [`source_versions`](tables/source_versions.md) |

## Conversation records and post-call work

| Table | One row | Writer | References |
|---|---|---|---|
| [`transcript_turns`](tables/transcript_turns.md) | One ordered speaker turn during a call | Tutor | [`sessions`](tables/sessions.md) |
| [`transcripts`](tables/transcripts.md) | One verified archive per session | Recall running archive_transcript | [`sessions`](tables/sessions.md) |
| [`post_call_jobs`](tables/post_call_jobs.md) | One independently retryable task per call and task type | Recall and its recovery process | [`sessions`](tables/sessions.md) |
| [`session_artifacts`](tables/session_artifacts.md) | One current learner-facing report per call | Recall running conversation_synthesis | [`sessions`](tables/sessions.md) |

## Metering and delivery

| Table | One row | Writer | References |
|---|---|---|---|
| [`usage_events`](tables/usage_events.md) | One measured unit of service consumption | Each component that observes actual consumption | [`users`](tables/users.md), [`workspaces`](tables/workspaces.md), [`sessions`](tables/sessions.md), [`source_versions`](tables/source_versions.md) |
| [`worker_failures`](tables/worker_failures.md) | One rejected delivery without a trusted job | Index or Recall | Logical event reference only |
| [`outbox_events`](tables/outbox_events.md) | One logical message awaiting or recording publication | Desk, Tutor and workers enqueue events. The relay updates dispatch fields. | — |

## Read views and trigger

| Object | Reads or changes | Intended use |
|---|---|---|
| [`source_catalog`](views/source_catalog.md) | Workspaces, sources, target and active versions, target job | Show progress and whether a usable version exists. |
| [`visible_chunks`](views/visible_chunks.md) | Chunks, active source versions, sources and workspaces | Retrieve published evidence within the authorized workspace and profile. |
| [`call_plan`](02-call-lifecycle.md) | Runs `enforce_call_plan()` before a session insert or update | Validate transitions, claim the account’s call slot and account for final duration. |

## How to read the field dictionaries

- **Nullable** describes the column declaration, including primary-key requirements. A separate check or trigger can make a normally nullable field mandatory in a specific state.
- **SQL default** applies when the insert omits a field. A dash means no declared default. Generated fields are computed by PostgreSQL.
- **Keys** list unique constraints and foreign keys, including composite ownership checks. Unique and primary keys get their own supporting indexes. Explicit indexes are listed separately.
- **Writers** are the intended application owners. The baseline does not install database permissions. It defines no cascading deletes. Check incoming references before removing rows.
- **JSON examples** illustrate service contracts. The SQL checks only the shapes, values and types shown in each page’s database rules. Short labels such as W1 and J1 stand for UUIDs in narrative examples.

[Next · Plan and call lifecycle](02-call-lifecycle.md)
