# `workspaces`

[Database overview](../README.md) · [Table map](../01-table-map.md) · Learning and calls

**One row represents** one persistent study space.

A learner can return to the same objective, instructions and sources across many calls. The workspace is also the boundary used to isolate retrieved evidence.

- **Writers**  Desk.
- **Readers**  Desk dashboard, Tutor and both workers.
- **References**  [`users`](users.md)
- **Referenced by**  [`sessions`](sessions.md), [`workspace_memory`](workspace_memory.md), [`sources`](sources.md), [`usage_events`](usage_events.md)

## Fields

| Column | PostgreSQL type | Nullable | SQL default | Meaning |
|---|---|---|---|---|
| `id` | `uuid` | No | `gen_random_uuid()` | Stable workspace ID passed through source, call and retrieval operations. |
| `user_id` | `uuid` | No | — | Sole owning account in V1. Resolve this from authenticated context. |
| `title` | `text` | No | — | Dashboard label, such as “Backend interview practice”. |
| `learning_objective` | `text` | Yes | — | Long-lived goal used to plan explanations and practice. |
| `custom_instructions` | `text` | Yes | — | Learner instructions shared across calls, subject to the agent’s core behavior rules. |
| `created_at` | `timestamptz` | No | `now()` | Time the learner created the workspace. |
| `updated_at` | `timestamptz` | No | `now()` | Last change to the workspace record. Child updates do not automatically bump it. |
| `deleted_at` | `timestamptz` | Yes | — | Soft-deletion time. Both retrieval views exclude workspaces carrying this marker. |

## Ownership and deletion

A workspace can exist before its first source or call. Two workspaces can share a title. A call must reference a valid `(user_id, workspace_id)` pair. The owner index supports listing undeleted workspaces by recency.

**Service rule.** Check active membership through the owner before every workspace read or write. Handle open calls and jobs when hiding a workspace. A deletion timestamp hides it from search and admission but leaves child rows, private objects and older call history in storage until a separate retention process acts.

## Database rules

### Keys and relationships

- `PRIMARY KEY (id)`
- `FOREIGN KEY (user_id) REFERENCES users(id)`
- `UNIQUE (user_id,id)`

### Explicit indexes

- `CREATE INDEX workspaces_owner ON workspaces(user_id,updated_at DESC) WHERE deleted_at IS NULL`

---

Previous · [`user_entitlements`](user_entitlements.md)  |  [SQL baseline](../schema.sql)  |  Next · [`sessions`](sessions.md)
