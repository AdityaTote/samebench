# `auth_identities`

[Database overview](../README.md) · [Table map](../01-table-map.md) · Accounts and access

**One row represents** one linked Google identity per account.

This row lets a returning learner sign in after Google changes the contact email on their account. The stable provider subject identifies the login.

- **Writers**  Desk.
- **Readers**  Desk Google sign-in and account linking.
- **References**  [`users`](users.md)

## Fields

| Column | PostgreSQL type | Nullable | SQL default | Meaning |
|---|---|---|---|---|
| `user_id` | `uuid` | No | — | The local account. This primary key limits V1 to one external identity per learner. |
| `provider` | `text` | No | `'google'` | Identity issuer label. V1 accepts only `google`. |
| `provider_subject` | `text` | No | — | The nonblank `sub` from a verified Google ID token. Store it as opaque text. |
| `linked_at` | `timestamptz` | No | `now()` | When Desk accepted the association with the local account. |

## Lookup and linking

Desk verifies the ID token and looks up the pair `(provider, provider_subject)`. A matching row resolves to its `user_id`. If only an email matches, require an explicit account-linking flow that proves ownership. A second account cannot claim the same provider subject.

The Google token is transient. [auth_sessions](auth_sessions.md) holds Samebench login state. A future integration that calls another Google API would need a separate authorization design.

## Database rules

### Keys and relationships

- `PRIMARY KEY (user_id)`
- `FOREIGN KEY (user_id) REFERENCES users(id)`
- `UNIQUE (provider,provider_subject)`

### Additional checks and generated values

- `CHECK (provider='google')`
- `CHECK (btrim(provider_subject) <> '')`

---

Previous · [`users`](users.md)  |  [SQL baseline](../schema.sql)  |  Next · [`auth_sessions`](auth_sessions.md)
