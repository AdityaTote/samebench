# `user_profiles`

[Database overview](../README.md) · [Table map](../01-table-map.md) · Accounts and access

**One row represents** one profile per learner.

The agent needs both explicit preferences and durable observations that apply across subjects. Keeping them in separate columns lets a learner override an inference without losing other profile settings.

- **Writers**  Desk for preferences and avatar, Tutor and Recall for memory.
- **Readers**  Desk profile UI and Tutor context builder.
- **References**  [`users`](users.md)

## Fields

| Column | PostgreSQL type | Nullable | SQL default | Meaning |
|---|---|---|---|---|
| `user_id` | `uuid` | No | — | Account whose preferences and general memory this row describes. |
| `display_name` | `text` | Yes | — | Optional name used in the UI and greeting. |
| `avatar_key` | `text` | Yes | — | Private object key for the profile image. Resolve it to temporary access when needed. |
| `preferred_language` | `text` | Yes | — | Explicit language choice. Null lets the agent follow the current conversation. |
| `onboarding_completed_at` | `timestamptz` | Yes | — | Desk sets this on successful onboarding and clears it on profile reset. Null means setup is pending. |
| `preferences` | `jsonb` | No | `'{}'` | JSON object of learner-selected options, such as desired depth or speaking pace. |
| `memory_md` | `text` | No | `''` | Markdown observations that should apply across workspaces. Exclude temporary questions and source excerpts. |
| `memory_revision` | `bigint` | No | `0` | Version counter for guarded memory updates. Increment after a successful patch. |
| `updated_at` | `timestamptz` | No | `now()` | Time of the last profile or memory change, set by the writer. |

## Example and write discipline

A learner selects English and sets the following preferences.

```json
{"depth":"intermediate","examples":"practical"}
```

A useful learned note is “Often explains a concept back after seeing a small worked example.” Progress on a particular Redis topic belongs in [workspace_memory](workspace_memory.md).

**Service rule.** Explicit choices take precedence. Guard a learned update with the revision read by the worker, update only the memory columns and timestamp, and reload on conflict. The database checks the object shape of preferences and nonnegative revision. It cannot resolve competing observations.

## Database rules

### Keys and relationships

- `PRIMARY KEY (user_id)`
- `FOREIGN KEY (user_id) REFERENCES users(id)`

### Additional checks and generated values

- `CHECK (jsonb_typeof(preferences)='object')`
- `CHECK (memory_revision >= 0)`

---

Previous · [`auth_sessions`](auth_sessions.md)  |  [SQL baseline](../schema.sql)  |  Next · [`plans`](plans.md)
