# `sessions`

[Database overview](../README.md) · [Table map](../01-table-map.md) · Learning and calls

**One row represents** one voice conversation.

A session is the unit of call history, transcript order, connected duration and post-call analysis. Returning tomorrow creates a new session in the same workspace. A short network outage resumes the current one.

- **Writers**  Desk creates and admits the call, Tutor records progress and closes it, Recall may set the title.
- **Readers**  Desk history, Tutor recovery and Recall.
- **References**  [`workspaces`](workspaces.md)
- **Referenced by**  [`user_entitlements`](user_entitlements.md), [`session_memory`](session_memory.md), [`transcript_turns`](transcript_turns.md), [`transcripts`](transcripts.md), [`post_call_jobs`](post_call_jobs.md), [`session_artifacts`](session_artifacts.md), [`usage_events`](usage_events.md)

## Fields

| Column | PostgreSQL type | Nullable | SQL default | Meaning |
|---|---|---|---|---|
| `id` | `uuid` | No | `gen_random_uuid()` | Call identity. Keep it stable through network reconnects and use it to deduplicate downstream work. |
| `user_id` | `uuid` | No | — | Account consuming the allowance. The workspace owner must match. |
| `workspace_id` | `uuid` | No | — | Persistent study context for the call. |
| `title` | `text` | Yes | — | Human-readable call title. May be filled after synthesis. |
| `initial_instruction` | `text` | Yes | — | One-call direction, such as “Quiz me on the last two topics.” |
| `title_edited_at` | `timestamptz` | Yes | — | Set by Desk for a learner rename. Recall may write a title only while null. |
| `setup_expires_at` | `timestamptz` | Yes | — | Fixed on admission. Renewal never extends setup. |
| `grant_id` | `uuid` | Yes | — | Current grant identifier, equal to the signed jti. |
| `grant_expires_at` | `timestamptz` | Yes | — | Expiry capped at the setup or reconnect deadline. |
| `grant_consumed_at` | `timestamptz` | Yes | — | Set once when Tutor claims this grant. Reset only on replacement or invalidation. |
| `lease_owner` | `text` | Yes | — | Unique Tutor peer owner for this claim. |
| `lease_generation` | `bigint` | No | `0` | Increase on every new claim. Old owners cannot write. |
| `lease_until` | `timestamptz` | Yes | — | Deadline for this owner to renew or lose its claim. |
| `status` | `text` | No | `'created'` | Call lifecycle state. See the transition table in the call guide. |
| `started_at` | `timestamptz` | Yes | — | When the call began. Use a consistent connected-start convention in Tutor. |
| `reconnect_until` | `timestamptz` | Yes | — | Deadline for resuming a dropped connection. Required in `reconnecting`. |
| `ended_at` | `timestamptz` | Yes | — | Closure timestamp. Required for `ended` and cannot precede a known start. |
| `end_reason` | `text` | Yes | — | Service-provided explanation, such as learner hangup, timeout or exhausted allowance. |
| `duration_remainder_ms` | `smallint` | No | `0` | Tutor carries 0–999 connected milliseconds across checkpoints and reconnects. Final settlement uses whole seconds. |
| `duration_seconds` | `integer` | No | `0` | Monotonic connected time in seconds. Starts at zero and is bounded by the issued budget. Exclude setup and offline intervals. |
| `budget_seconds` | `integer` | Yes | — | Maximum total connected seconds issued at admission. Null before admission. The trigger fixes the budget for this call. |
| `created_at` | `timestamptz` | No | `now()` | When Desk opened the record, possibly before media connected. |
| `updated_at` | `timestamptz` | No | `now()` | Timestamp set on call state, duration or title changes. |

## Trigger behavior

The `call_plan` trigger invokes `enforce_call_plan()` before inserts and updates. Insert a `created` row first. Set `setup_expires_at` and the initial grant fields when transitioning it to `connecting` to obtain `budget_seconds`. The trigger checks access, reserves the user’s call slot, rejects decreasing duration and fixes the status and duration after finalization. Recall must guard its title update with `title_edited_at IS NULL`.

**Service rule.** Measure connected time, stop at the issued budget, expire reconnect grace, finalize delivered speech and write the completion event. PostgreSQL cannot detect a disconnected browser or stop media playback. [Call lifecycle and recovery](../02-call-lifecycle.md) describes each allowed transition and side effect.

## Database rules

### Keys and relationships

- `PRIMARY KEY (id)`
- `FOREIGN KEY (user_id,workspace_id) REFERENCES workspaces(user_id,id)`
- `UNIQUE (user_id,id)`
- `UNIQUE (workspace_id,id)`

### Additional checks and generated values

- `CHECK (lease_generation >= 0)`
- `CHECK ((lease_owner IS NULL) = (lease_until IS NULL))`
- `CHECK ((grant_id IS NULL) = (grant_expires_at IS NULL))`
- `CHECK (grant_consumed_at IS NULL OR (grant_id IS NOT NULL AND grant_consumed_at < grant_expires_at))`
- `CHECK (status <> 'connecting' OR setup_expires_at IS NOT NULL)`
- `CHECK (status IN ('created','connecting','active','reconnecting','ended','failed'))`
- `CHECK (duration_seconds >= 0)`
- `CHECK (budget_seconds > 0)`
- `CHECK (status NOT IN ('created','connecting') OR duration_seconds=0)`
- `CHECK (budget_seconds IS NOT NULL OR duration_seconds=0)`
- `CHECK (duration_seconds <= budget_seconds)`
- `CHECK (ended_at IS NULL OR started_at IS NULL OR ended_at >= started_at)`
- `CHECK (status <> 'ended' OR (ended_at IS NOT NULL AND duration_seconds IS NOT NULL))`
- `CHECK (status <> 'reconnecting' OR reconnect_until IS NOT NULL)`

### Explicit indexes

- `CREATE INDEX sessions_setup_due ON sessions(setup_expires_at) WHERE status='connecting'`
- `CREATE INDEX sessions_lease_due ON sessions(lease_until) WHERE lease_owner IS NOT NULL`
- `CREATE INDEX sessions_reconnect_due ON sessions(reconnect_until) WHERE status='reconnecting'`
- `CREATE INDEX sessions_history ON sessions(workspace_id,created_at DESC)`

---

Previous · [`workspaces`](workspaces.md)  |  [SQL baseline](../schema.sql)  |  Next · [`session_memory`](session_memory.md)
