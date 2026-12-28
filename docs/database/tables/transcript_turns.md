# `transcript_turns`

[Database overview](../README.md) · [Table map](../01-table-map.md) · Conversation records and post-call work

**One row represents** one ordered speaker turn during a call.

Tutor persists dialogue incrementally so a crash near hangup cannot erase an entire lesson. Each assistant row uses a stable response UUID and is extended with settled sentence prefixes under the active session lease. The transcript records what the learner said and what the agent actually delivered.

- **Writers**  Tutor.
- **Readers**  Tutor recovery, Recall and authorized transcript reads.
- **References**  [`sessions`](sessions.md)

## Fields

| Column | PostgreSQL type | Nullable | SQL default | Meaning |
|---|---|---|---|---|
| `id` | `uuid` | No | `gen_random_uuid()` | Stable turn UUID. Preserve it in the exported JSON for evidence references. |
| `session_id` | `uuid` | No | — | Call containing this turn. |
| `sequence_no` | `bigint` | No | — | Positive position unique within this session. Use this for replay and export order. |
| `speaker` | `text` | No | — | Participant role. V1 allows `user` and `agent`. |
| `content` | `text` | No | — | Recognized learner speech or the confirmed played portion of the agent’s answer. |
| `start_ms` | `bigint` | No | — | Nonnegative offset from the start of the call in milliseconds. |
| `end_ms` | `bigint` | Yes | — | Optional ending offset. Must be at or after `start_ms`. |
| `interrupted` | `boolean` | No | `false` | Whether the speaker was cut off before completing the intended turn. |
| `is_final` | `boolean` | No | `false` | True when the writer considers the recorded segment settled for replay and export. |
| `citations` | `jsonb` | No | `'[]'` | Array of source and location snapshots supporting this turn. The service validates the referenced evidence. |
| `created_at` | `timestamptz` | No | `now()` | When the database first recorded the turn. |

## Interruption example

The model produces four sentences. The learner interrupts after hearing the first. Store the confirmed first sentence, set `interrupted = true`, then mark the segment final when its playback boundary is settled. The post-call summary must not assume the learner heard the other sentences.

A possible citation is `{"source_id":"S1","version":1,"chunk_id":"K12","page":24}`. These short IDs illustrate UUIDs. Keep the reference available silently during teaching. Recheck current source access when exposing it.

**Service rule.** Coordinate turn writes with call closure under the session lock. Resolve unfinished rows explicitly. The schema does not freeze rows automatically on hangup.

## Database rules

### Keys and relationships

- `PRIMARY KEY (id)`
- `FOREIGN KEY (session_id) REFERENCES sessions(id)`
- `UNIQUE (session_id,sequence_no)`

### Additional checks and generated values

- `CHECK (sequence_no > 0)`
- `CHECK (speaker IN ('user','agent'))`
- `CHECK (start_ms >= 0)`
- `CHECK (end_ms >= start_ms)`
- `CHECK (jsonb_typeof(citations)='array')`

---

Previous · [`chunks`](chunks.md)  |  [SQL baseline](../schema.sql)  |  Next · [`transcripts`](transcripts.md)
