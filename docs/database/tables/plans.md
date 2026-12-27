# `plans`

[Database overview](../README.md) · [Table map](../01-table-map.md) · Accounts and access

**One row represents** one set of access terms.

Every learner assigned to the same plan shares a definition of the allowance. Individual use accumulates on the account assignment, so one learner’s calls cannot consume another learner’s time.

- **Writers**  Schema seed or authorized plan administration.
- **Readers**  Desk plan display and the call_plan trigger.
- **Referenced by**  [`user_entitlements`](user_entitlements.md)

## Fields

| Column | PostgreSQL type | Nullable | SQL default | Meaning |
|---|---|---|---|---|
| `code` | `text` | No | — | Stable plan key referenced by assignments. The seed uses `trial`. |
| `name` | `text` | No | — | Display name used by the dashboard. The seed uses `Trial`. |
| `voice_limit_seconds` | `integer` | No | — | Lifetime connected voice time per assigned account. Zero prevents a new call. The V1 seed is 1,200 seconds. |
| `limits` | `jsonb` | No | `'{}'` | JSON object reserved for other feature limits. The baseline starts empty and defines no enforcement for extra keys. |

## Trial arithmetic

The seed grants 20 minutes in total across a learner’s workspaces. After a 90-second call, their assignment records 90 seconds used. The plan itself still reads 1,200. A new login leaves 1,110 seconds available.

When terms change, define a new code and decide explicitly how existing assignments carry over. Editing an existing limit changes every account that references it. V1 has no renewal scheduler, payment workflow or monthly reset.

See [account assignments](user_entitlements.md) and [call admission](../02-call-lifecycle.md).

## Database rules

### Keys and relationships

- `PRIMARY KEY (code)`

### Additional checks and generated values

- `CHECK (voice_limit_seconds >= 0)`
- `CHECK (jsonb_typeof(limits)='object')`

---

Previous · [`user_profiles`](user_profiles.md)  |  [SQL baseline](../schema.sql)  |  Next · [`user_entitlements`](user_entitlements.md)
