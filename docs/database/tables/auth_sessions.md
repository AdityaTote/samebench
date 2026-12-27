# `auth_sessions`

[Database overview](../README.md) · [Table map](../01-table-map.md) · Accounts and access

**One row represents** one device login.

Each browser login gets its own refresh credential. Revoking access on a shared laptop leaves the learner’s other devices and study records intact.

- **Writers**  Desk.
- **Readers**  Desk refresh, sign-out and account management.
- **References**  [`users`](users.md)

## Fields

| Column | PostgreSQL type | Nullable | SQL default | Meaning |
|---|---|---|---|---|
| `id` | `uuid` | No | `gen_random_uuid()` | Local login ID. A device may create a fresh login after sign-out. |
| `user_id` | `uuid` | No | — | Account allowed to refresh this login. |
| `refresh_token_hash` | `text` | No | — | Unique digest of the random Samebench refresh credential. Keep the raw credential out of API results, telemetry and logs. |
| `created_at` | `timestamptz` | No | `now()` | Time this login was established. |
| `expires_at` | `timestamptz` | No | — | Absolute refresh deadline. Must follow creation. |
| `revoked_at` | `timestamptz` | Yes | — | When a service invalidated this credential. Null means no explicit revocation. |

## Refresh decision

For a matching digest, check `revoked_at IS NULL`, `expires_at > now()` and an active, undeleted account. The partial index on unrevoked rows also contains expired records. Desk must check the deadline separately.

A learner can make three [voice calls](sessions.md) on one login. Hanging up closes a call. Signing out revokes the login.

## Database rules

### Keys and relationships

- `PRIMARY KEY (id)`
- `FOREIGN KEY (user_id) REFERENCES users(id)`
- `UNIQUE (refresh_token_hash)`

### Additional checks and generated values

- `CHECK (expires_at > created_at)`

### Explicit indexes

- `CREATE INDEX auth_sessions_user ON auth_sessions(user_id) WHERE revoked_at IS NULL`

---

Previous · [`auth_identities`](auth_identities.md)  |  [SQL baseline](../schema.sql)  |  Next · [`user_profiles`](user_profiles.md)
