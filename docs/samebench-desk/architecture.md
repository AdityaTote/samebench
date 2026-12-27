# Desk architecture

[Desk](README.md) / HTTP application design

Desk is the public application boundary. An authenticated account supplies the scope. A client-supplied ID selects a resource within that scope. Another learner’s resource returns 404.

```mermaid
flowchart TD
    B["Web client"] --> D["Desk HTTP API"]
    D --> A["Identity and profile"]
    D --> W["Workspace and sources"]
    D --> C["Admission and results"]
    A --> G["Google identity"]
    W --> S["Private objects"]
    A --> P[("PostgreSQL")]
    W --> P
    C --> P
    P -->|"Committed work"| Q["Outbox relay to Index"]
    C -->|"Grant returned via browser"| T["Tutor signaling"]
```

## Modules

| Area | Decision | Result |
| --- | --- | --- |
| [Identity](api/authentication.md) | New account, login or explicit provider link? | Create a single entitlement on admission. A Google email match alone cannot prove account ownership |
| [Profile](api/profile.md) | What has the learner explicitly chosen? | Validate settings and avatar receipts. Protect learned memory and completion metadata |
| [Workspaces](api/workspaces.md) | Does this learner own a live workspace? | Persist the goal and teaching instructions. Hide deleted resources immediately |
| [Sources](api/sources.md) | Has Desk verified the actual input? | Queue a single job per accepted revision. Expose target progress and active availability |
| [Calls](api/sessions.md) | Is material searchable and the account eligible? | Reserve the account slot before returning a grant |
| [Results](api/results.md) | Which outputs are available? | Return authorized transcript pages and study reports independently |
| [Usage](api/usage.md) | How much time remains? | Deduct settled usage and current persisted connected seconds. Meter providers separately |

## Three transactions worth reviewing

**Registration.** Resolve a verified provider subject or password account. Create the account, profile, entitlement and any new identity together. Recheck the proved identity after a conflict. Never reset a trial during sign-in or linking.

**Source acceptance.** Check the object before taking database locks. Under the lock, recheck the workspace, target and pending state. Commit the accepted revision, job and outbox together. Repeated completion resolves to the existing job. An avatar bypasses Index.

**Admission.** A Join click inserts a session in `created` and changes it to `connecting` in one transaction. The trigger serializes competing calls through the entitlement. Commit the scoped request record and grant identity with the budget before signing. If signing fails, verify the same unused setup still owns the slot before closing it. [Call lifecycle](../database/02-call-lifecycle.md) covers setup failure and recovery.

## Client recovery

Retry a timed-out creation with its original idempotency key and identical body. Reconcile a 409 against the original session before attempting a new Join. The API specifies a 24-hour retry window. [Request records](../database/tables/idempotency_keys.md) preserve resource identity. [Session grants](../database/tables/sessions.md) control one-use admission. Show committed progress through Desk even while a worker is recovering.
