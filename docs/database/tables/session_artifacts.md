# `session_artifacts`

[Database overview](../README.md) · [Table map](../01-table-map.md) · Conversation records and post-call work

**One row represents** one current learner-facing report per call.

The report belongs to the completed call, so a new conversation in the same workspace leaves earlier reports intact. The workspace’s evolving learning notes serve a separate purpose.

- **Writers**  Recall running conversation_synthesis.
- **Readers**  Desk call-history and notes screens.
- **References**  [`sessions`](sessions.md)

## Fields

| Column | PostgreSQL type | Nullable | SQL default | Meaning |
|---|---|---|---|---|
| `session_id` | `uuid` | No | — | Primary key and owning call. The generated title is stored in `sessions.title`. |
| `description` | `text` | Yes | — | Optional short preview for the call-history list. |
| `summary` | `text` | No | — | Required concise explanation of what happened during the call. |
| `key_points` | `jsonb` | No | `'[]'` | Main ideas, questions or decisions, represented by the service as a JSON array. |
| `detailed_notes_md` | `text` | Yes | — | Optional Markdown study notes. A short exchange may need only a summary. |
| `unresolved_questions` | `jsonb` | No | `'[]'` | Open questions the learner can revisit. |
| `revision_topics` | `jsonb` | No | `'[]'` | Concepts worth reviewing before moving on. |
| `next_topics` | `jsonb` | No | `'[]'` | Suggested next lessons derived from the conversation. |
| `source_references` | `jsonb` | No | `'[]'` | Structured references to supporting material. Check source access again when presenting details. |
| `created_at` | `timestamptz` | No | `now()` | When the first report was saved. |
| `updated_at` | `timestamptz` | No | `now()` | Last successful regeneration or revision. |

## Example report

A learner compared expiry with explicit invalidation. The summary covers the comparison. A revision topic might be “stale reads” and an unresolved question might be “What happens if two writers race?”

Use the same session key on a synthesis retry. Keep the previous valid report until a replacement is ready. The JSON columns default to empty arrays, but the DDL does not enforce their element shape or even their array type. Validate structured output in the worker.

## Database rules

### Keys and relationships

- `PRIMARY KEY (session_id)`
- `FOREIGN KEY (session_id) REFERENCES sessions(id)`

---

Previous · [`post_call_jobs`](post_call_jobs.md)  |  [SQL baseline](../schema.sql)  |  Next · [`usage_events`](usage_events.md)
