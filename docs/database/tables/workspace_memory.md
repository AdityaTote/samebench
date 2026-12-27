# `workspace_memory`

[Database overview](../README.md) · [Table map](../01-table-map.md) · Learning and calls

**One row represents** one learning record per workspace.

The next call needs the learner’s progress and unresolved questions without reloading every transcript. One workspace can record strong database knowledge while another tracks early progress in a new subject.

- **Writers**  Tutor and Recall.
- **Readers**  Tutor at call start and during teaching.
- **References**  [`workspaces`](workspaces.md)

## Fields

| Column | PostgreSQL type | Nullable | SQL default | Meaning |
|---|---|---|---|---|
| `workspace_id` | `uuid` | No | — | Workspace whose calls supplied the observations. |
| `notes_md` | `text` | No | `''` | Short Markdown handoff to the next teacher, written for easy reading. |
| `learning_state_md` | `text` | No | `''` | Markdown learning record with evidence, observed gaps, useful teaching approaches and next steps. |
| `revision` | `bigint` | No | `0` | Last accepted patch version. Writers compare it before applying changes. |
| `updated_at` | `timestamptz` | No | `now()` | Last successful memory update. |

## Example of an evidence-backed update

```markdown
## Cache-aside
- Demonstrated the read path on a cache miss. Evidence from session `C1`, turn `T18`.
- Open question about what happens after a concurrent write.
- Teaching approach to try again — trace two requests against one key.
- Next check — predict the next read after a write.
```

Use `notes_md` for the short next-call handoff and `learning_state_md` for the longer subject history. Commit both Markdown strings with one revision increment. On conflict, reload the latest record and merge only supported changes. Preserve later corrections and deduplicate by session and turn. Never use a stale full-document replacement.

The strings above stand for UUIDs. Each observation should capture what the learner demonstrated. An affirmation alone is weak evidence. IDs in Markdown have no foreign keys. Keep evidence resolvable in the authorized archive if live turns are pruned.

When yesterday’s analysis finishes after today’s voice update, [compare revisions](../04-worker-reliability.md). Reconcile the older evidence with the current state before saving a patch. Keep general preferences in [user_profiles](user_profiles.md).

## Database rules

### Keys and relationships

- `PRIMARY KEY (workspace_id)`
- `FOREIGN KEY (workspace_id) REFERENCES workspaces(id)`

### Additional checks and generated values

- `CHECK (revision >= 0)`

---

Previous · [`session_memory`](session_memory.md)  |  [SQL baseline](../schema.sql)  |  Next · [`sources`](sources.md)
