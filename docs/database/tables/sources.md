# `sources`

[Database overview](../README.md) · [Table map](../01-table-map.md) · Source ingestion and search

**One row represents** one logical resource in a workspace.

The source keeps a stable identity when a learner replaces a file. Separate target and active pointers let retrieval continue using the last complete input while the worker prepares its replacement.

- **Writers**  Desk creates, replaces and deletes sources. Index switches the active version.
- **Readers**  Desk source catalog, Index and Tutor.
- **References**  [`workspaces`](workspaces.md), [`source_versions`](source_versions.md)
- **Referenced by**  [`source_versions`](source_versions.md)

## Fields

| Column | PostgreSQL type | Nullable | SQL default | Meaning |
|---|---|---|---|---|
| `id` | `uuid` | No | `gen_random_uuid()` | Permanent source ID. Keep it when replacing the document. |
| `workspace_id` | `uuid` | No | — | Workspace that owns the entire version history. |
| `title` | `text` | No | — | Learner-facing name used in the catalog and retrieval results. |
| `metadata` | `jsonb` | No | `'{}'` | JSON object for stable labels, tags and preferences that survive replacement. |
| `target_version` | `integer` | No | `1` | Positive version number requested most recently. Defaults to 1. Used for progress and error display. |
| `active_version` | `integer` | Yes | — | Published version number. Null when no version is searchable. It cannot exceed the target. |
| `deleted_at` | `timestamptz` | Yes | — | Soft-deletion time. Setting it requires clearing the active version. |
| `created_at` | `timestamptz` | No | `now()` | When the catalog entry was created. |
| `updated_at` | `timestamptz` | No | `now()` | When title, metadata, target, active version or deletion state last changed. |

## The first insert is a pair

The first source points to version 1, and that version points back to its source. The `target_version_fk` check is deferred until commit. Insert the source first, then its first [source_versions](source_versions.md) row in the same transaction. Committing the source alone fails. The active pointer is checked immediately.

## Failed replacement

If version 2 fails while 1 is ready, leave `target_version = 2` and `active_version = 1`. The [catalog](../views/source_catalog.md) reports both facts. Switching the pointer requires a validated, current result. The foreign key verifies version identity, while publication logic verifies readiness. See [source lifecycle](../03-source-lifecycle.md).

## Database rules

### Keys and relationships

- `PRIMARY KEY (id)`
- `FOREIGN KEY (workspace_id) REFERENCES workspaces(id)`
- `UNIQUE (workspace_id,id)`
- `FOREIGN KEY (workspace_id,id,target_version) REFERENCES source_versions(workspace_id,source_id,version) DEFERRABLE INITIALLY DEFERRED`
- `FOREIGN KEY (workspace_id,id,active_version) REFERENCES source_versions(workspace_id,source_id,version)`

### Additional checks and generated values

- `CHECK (jsonb_typeof(metadata)='object')`
- `CHECK (target_version > 0)`
- `CHECK (active_version IS NULL OR active_version BETWEEN 1 AND target_version)`
- `CHECK (deleted_at IS NULL OR active_version IS NULL)`

### Explicit indexes

- `CREATE INDEX sources_catalog ON sources(workspace_id,created_at DESC) WHERE deleted_at IS NULL`

---

Previous · [`workspace_memory`](workspace_memory.md)  |  [SQL baseline](../schema.sql)  |  Next · [`source_versions`](source_versions.md)
