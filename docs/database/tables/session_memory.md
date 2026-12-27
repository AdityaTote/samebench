# `session_memory`

[Database overview](../README.md) · [Table map](../01-table-map.md) · Learning and calls

**One row represents** one resumable checkpoint per call.

A compact snapshot avoids rebuilding an interrupted lesson from the first turn. The agent can restore recent state and replay only later confirmed dialogue.

- **Writers**  Tutor.
- **Readers**  Tutor for recovery and compaction. Recall for optional context after closure.
- **References**  [`sessions`](sessions.md)

## Fields

| Column | PostgreSQL type | Nullable | SQL default | Meaning |
|---|---|---|---|---|
| `session_id` | `uuid` | No | — | Call whose in-progress state this checkpoint represents. |
| `through_seq` | `bigint` | No | `0` | Last contiguous transcript sequence already reflected in the snapshot. Zero means no turns have been applied. |
| `state_md` | `text` | No | `''` | Markdown checkpoint with the current concept, conversation summary, pending question and next step. |
| `revision` | `bigint` | No | `0` | Nonnegative counter used to reject stale snapshot writes. |
| `updated_at` | `timestamptz` | No | `now()` | Most recent checkpoint write. |

## Recovery example

```markdown
## Cache invalidation
We covered cache hits and expiry.

### Pending question
What if a write happens before expiry?

### Next step
Compare expiry with explicit invalidation.
```

Tutor writes this Markdown and advances `through_seq` under the same revision guard. Recall may read it after closure for context. The sealed dialogue takes precedence over an incomplete snapshot.

If `through_seq = 40` and 46 turns are durable, restore the snapshot and replay confirmed turns 41 through 46 in order. Handle any unfinished segment separately. Persist only progress supported by committed dialogue.

The database does not validate the sequence against [transcript_turns](transcript_turns.md) or advance the revision automatically. The writer must check both. Live state can stay in process between checkpoints. V1 needs no Redis instance.

## Database rules

### Keys and relationships

- `PRIMARY KEY (session_id)`
- `FOREIGN KEY (session_id) REFERENCES sessions(id)`

### Additional checks and generated values

- `CHECK (through_seq >= 0)`
- `CHECK (revision >= 0)`

---

Previous · [`sessions`](sessions.md)  |  [SQL baseline](../schema.sql)  |  Next · [`workspace_memory`](workspace_memory.md)
