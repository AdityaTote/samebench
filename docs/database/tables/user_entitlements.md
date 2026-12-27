# `user_entitlements`

[Database overview](../README.md) · [Table map](../01-table-map.md) · Accounts and access

**One row represents** one account’s current plan assignment.

An entitlement answers two questions. Does this learner have access now, and how many seconds have their closed calls used? The active call pointer also prevents two devices from simultaneously claiming the same allowance.

- **Writers**  Desk assigns access. The call_plan trigger updates the call pointer and time used.
- **Readers**  Desk dashboard, call admission and recovery.
- **References**  [`users`](users.md), [`plans`](plans.md), [`sessions`](sessions.md)

## Fields

| Column | PostgreSQL type | Nullable | SQL default | Meaning |
|---|---|---|---|---|
| `user_id` | `uuid` | No | — | Account receiving the allowance. The primary key allows at most one assignment. |
| `plan_code` | `text` | No | `'trial'` | References the plan whose time limit applies. Defaults to `trial`. |
| `access_mode` | `text` | No | — | How the learner was admitted. Use `free` for open signup or `invite` after invitation acceptance. |
| `voice_used_seconds` | `integer` | No | `0` | Connected time accumulated from finalized calls, including time used before a failure. Excludes the current call until closure. |
| `active_session_id` | `uuid` | Yes | — | Same-owner session holding the call slot. Present during setup, connected speech and reconnect grace. Null when idle. |
| `granted_at` | `timestamptz` | No | `now()` | First instant the assignment is valid for admission. |
| `expires_at` | `timestamptz` | Yes | — | Optional end of access for starting calls. Must follow the grant time. |

## When this row changes

1. On signup or invitation acceptance, insert one assignment. On duplicate delivery keep its existing counter.
2. On `created → connecting`, PostgreSQL conditionally claims the empty slot and returns the remaining time to [sessions](sessions.md).
3. On reconnect, keep the same pointer. On a terminal transition, clear the pointer and add the final connected duration once.

While a call is open, displayed time left is the plan limit minus closed usage minus the active call’s connected duration, floored at zero. The current duration may lag playback until the next checkpoint.

**Service rule.** Preserve this row across sign-ins and workspace deletion. Defer changes to plan terms until the call closes. If a worker crashes, recover the same session before releasing its slot. Expiry checks apply to new calls. See the [full lifecycle](../02-call-lifecycle.md).

## Database rules

### Keys and relationships

- `PRIMARY KEY (user_id)`
- `FOREIGN KEY (user_id) REFERENCES users(id)`
- `FOREIGN KEY (plan_code) REFERENCES plans(code)`
- `FOREIGN KEY (user_id,active_session_id) REFERENCES sessions(user_id,id)`

### Additional checks and generated values

- `CHECK (access_mode IN ('free','invite'))`
- `CHECK (voice_used_seconds >= 0)`
- `CHECK (expires_at IS NULL OR expires_at > granted_at)`

### Explicit indexes

- `CREATE INDEX entitlement_plan ON user_entitlements(plan_code)`

---

Previous · [`plans`](plans.md)  |  [SQL baseline](../schema.sql)  |  Next · [`workspaces`](workspaces.md)
