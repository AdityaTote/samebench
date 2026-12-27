# `users`

[Database overview](../README.md) · [Table map](../01-table-map.md) · Accounts and access

**One row represents** one Samebench account.

The account gives one learner a stable owner ID across devices, workspaces and calls. A password login and a linked Google login resolve to this same account.

- **Writers**  Desk.
- **Readers**  Desk authentication and authorization, call admission.
- **Referenced by**  [`idempotency_keys`](idempotency_keys.md), [`auth_identities`](auth_identities.md), [`auth_sessions`](auth_sessions.md), [`user_profiles`](user_profiles.md), [`user_entitlements`](user_entitlements.md), [`workspaces`](workspaces.md), [`usage_events`](usage_events.md)

## Fields

| Column | PostgreSQL type | Nullable | SQL default | Meaning |
|---|---|---|---|---|
| `id` | `uuid` | No | `gen_random_uuid()` | Stable learner ID. Use this value for ownership checks even after an email change. |
| `email` | `text` | No | — | Account contact and local sign-in address. The normalized unique index ignores surrounding spaces and case. |
| `password_hash` | `text` | Yes | — | Encoded password verifier for local sign-in. A Google-only account can leave it null. Never store the password here. |
| `status` | `text` | No | `'active'` | Account state. `invited` is awaiting admission, `active` can use the product subject to its plan, and `suspended` blocks new calls. |
| `created_at` | `timestamptz` | No | `now()` | Time Desk registered the account. |
| `updated_at` | `timestamptz` | No | `now()` | Last account change. Set it on email, password or status changes. |
| `deleted_at` | `timestamptz` | Yes | — | Soft-deletion time. A populated value blocks new calls through the plan trigger. |

## Registering a learner

Desk creates an account and profile together. Add a plan assignment when access begins. A user in the `invited` state still needs activation. A returning Google user should resolve through [auth_identities](auth_identities.md).

**Database rule.** `' Sam@Example.com '` and `'sam@example.com'` compete for the same unique email, even when the older account has a deletion timestamp. The database stores the supplied spelling and rejects blank values.

**Service rule.** Enforce usable authentication methods, account state and ownership on each protected request. Neither the presence of a password nor an external identity is mandatory in the DDL. V1 sends no verification email. Require proof before linking accounts.

## Database rules

### Keys and relationships

- `PRIMARY KEY (id)`

### Additional checks and generated values

- `CHECK (btrim(email) <> '')`
- `CHECK (status IN ('active','suspended','invited'))`

### Explicit indexes

- `CREATE UNIQUE INDEX users_email ON users (lower(btrim(email)))`

---

Previous · [Table map](../01-table-map.md)  |  [SQL baseline](../schema.sql)  |  Next · [`auth_identities`](auth_identities.md)
