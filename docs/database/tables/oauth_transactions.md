# `oauth_transactions`

[Database overview](../README.md) · [Table map](../01-table-map.md) · Accounts and access

**One row represents** one short-lived Google OAuth sign-in or explicit account-linking transaction.

This row enforces single-use consumption of `state`, binds the transaction to the browser cookie, carries the PKCE verifier and OIDC nonce, and ties account-linking attempts to the authenticated user and login session.

- **Writers**  Desk.
- **Readers**  Desk Google OAuth callbacks.
- **References**  [`users`](users.md), [`auth_sessions`](auth_sessions.md)

## Fields

| Column | PostgreSQL type | Nullable | SQL default | Meaning |
|---|---|---|---|---|
| `id` | `uuid` | No | `gen_random_uuid()` | Transaction identifier. |
| `purpose` | `text` | No | — | Flow intent: `signin` or `link`. Reject submitting a `signin` transaction to the link callback and vice versa. |
| `state_hash` | `text` | No | — | Unique SHA-256 hex digest of the OAuth `state` query parameter. |
| `cookie_hash` | `text` | No | — | Unique SHA-256 hex digest of the random browser transaction cookie value. |
| `nonce` | `text` | No | — | OIDC nonce sent to Google and verified in the returned ID token. |
| `pkce_verifier` | `text` | No | — | PKCE S256 code verifier sent during token exchange. |
| `user_id` | `uuid` | Yes | — | Required when `purpose = 'link'`; null for `signin`. Must match the caller's verified access token. |
| `auth_session_id` | `uuid` | Yes | — | Required when `purpose = 'link'`; null for `signin`. Must match the caller's current login session. |
| `created_at` | `timestamptz` | No | `now()` | Time the transaction was started. |
| `expires_at` | `timestamptz` | No | — | Transaction deadline (10 minutes after creation in V1). |
| `consumed_at` | `timestamptz` | Yes | — | Set atomically when the callback consumes this attempt. Prevents replay. |

## Database rules

### Keys and relationships

- `PRIMARY KEY (id)`
- `UNIQUE (state_hash)`
- `UNIQUE (cookie_hash)`
- `FOREIGN KEY (user_id) REFERENCES users(id)`
- `FOREIGN KEY (auth_session_id) REFERENCES auth_sessions(id)`

### Additional checks and generated values

- `CHECK (purpose IN ('signin','link'))`
- `CHECK (btrim(nonce) <> '')`
- `CHECK (btrim(pkce_verifier) <> '')`
- `CHECK (expires_at > created_at)`
- `CHECK ((purpose = 'signin' AND user_id IS NULL AND auth_session_id IS NULL) OR (purpose = 'link' AND user_id IS NOT NULL AND auth_session_id IS NOT NULL))`

### Explicit indexes

- `CREATE INDEX oauth_transactions_expiry ON oauth_transactions(expires_at) WHERE consumed_at IS NULL`

---

Previous · [`auth_sessions`](auth_sessions.md)  |  [SQL baseline](../schema.sql)  |  Next · [`idempotency_keys`](idempotency_keys.md)
