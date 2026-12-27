# `idempotency_keys`

[Database overview](../README.md) · [Table map](../01-table-map.md) · [Master SQL](../schema.sql)

**One row represents** one creation request scoped to a learner, method, concrete path and client key.

Desk reads and writes these records for workspace and source creation, upload and avatar reservations, replacement and Join. See [request retries](../../samebench-desk/api/shared.md).

## Fields

| Column | PostgreSQL type | Nullable | SQL default | Meaning |
|---|---|---|---|---|
| `id` | `uuid` | No | `gen_random_uuid()` | Internal request record. |
| `user_id` | `uuid` | No | — | Account resolved from the login. |
| `idempotency_key` | `uuid` | No | — | Client key reused on timeout. |
| `method` | `text` | No | — | Uppercase HTTP method. |
| `path` | `text` | No | — | Canonical path including resource IDs. |
| `request_hash` | `text` | No | — | Fingerprint of the validated logical input, including defaults. |
| `resource_refs` | `jsonb` | No | — | Stable resource IDs, revision, job or pending avatar object reference. |
| `created_at` | `timestamptz` | No | `now()` | Time the request was recorded. |
| `expires_at` | `timestamptz` | No | — | Desk sets this to creation time plus 24 hours. |

## How to use this table

1. Authorize the request. Compute a stable fingerprint before signing or generating any temporary credentials. For external writes use a stable private operation key and verify existing bytes on retry.
2. In the same transaction as the resource write, insert the scoped key with preassigned IDs using `ON CONFLICT DO NOTHING RETURNING id`. Only the winner performs the business write. Complete the references before commit. Rollback removes the claim too.
3. On conflict lock and read the record. Recheck access. An unexpired matching fingerprint resolves to the original resources. A different fingerprint returns `409 IDEMPOTENCY_CONFLICT`. If a cleanup raced the lookup, repeat the claim. Replace expired records under lock. Clean up expired rows in bounded batches.
4. Rebuild the response from current state. Renew credentials only while eligible. Never store tokens, raw request bodies, signed URLs or copies of the response.

A replay of Join during unclaimed setup keeps the original session, budget and deadline. Follow the [call lifecycle](../02-call-lifecycle.md) once the call has started. Upload completion uses the existing revision and unique job directly.

## Database rules

### Keys and relationships

- `PRIMARY KEY (id)`
- `FOREIGN KEY (user_id) REFERENCES users(id)`
- `UNIQUE (user_id,method,path,idempotency_key)`

### Additional checks and generated values

- `CHECK (jsonb_typeof(resource_refs)='object')`
- `CHECK (expires_at > created_at)`

### Explicit indexes

- `CREATE INDEX idempotency_expiry ON idempotency_keys(expires_at)`
