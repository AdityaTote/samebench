# `transcripts`

[Database overview](../README.md) · [Table map](../01-table-map.md) · Conversation records and post-call work

**One row represents** one verified archive per session.

The full JSON transcript lives in private S3 after the call. This row is the durable lookup and verification record for that object.

- **Writers**  Recall running archive_transcript.
- **Readers**  Desk transcript retrieval and archive verification.
- **References**  [`sessions`](sessions.md)

## Fields

| Column | PostgreSQL type | Nullable | SQL default | Meaning |
|---|---|---|---|---|
| `id` | `uuid` | No | `gen_random_uuid()` | Database identity of the archive, independent of its storage path. |
| `session_id` | `uuid` | No | — | Unique call being archived. The constraint prevents a second current archive row. |
| `object_key` | `text` | No | — | Unique private storage path. Generate temporary download access only after ownership checks. |
| `object_version` | `text` | Yes | — | Pinned storage version if the bucket provides one. |
| `format_version` | `integer` | No | `1` | Positive JSON contract revision. Starts at 1 so future readers can handle earlier exports. |
| `size_bytes` | `bigint` | No | — | Verified size of the archived bytes, including the JSON structure. |
| `checksum` | `text` | No | — | Digest of the exact exported bytes. Define the algorithm and encoding consistently in the exporter and verifier. |
| `turn_count` | `bigint` | No | — | Nonnegative number of exported turns, checked against the sealed input. |
| `archived_at` | `timestamptz` | No | `now()` | When the verified archive was recorded. |

## After an interrupted export

If the upload succeeds but the database write fails, retry using the same call and deterministic private key. Compare the existing object and expected checksum before reusing it. A mismatched object requires investigation.

The row is absent while export is pending. Read [post_call_jobs](post_call_jobs.md) for status. Never prune live turns merely because an S3 object exists. Verify the archive, complete dependent processing and confirm recovery and retention requirements first.

## Database rules

### Keys and relationships

- `PRIMARY KEY (id)`
- `UNIQUE (session_id)`
- `FOREIGN KEY (session_id) REFERENCES sessions(id)`
- `UNIQUE (object_key)`

### Additional checks and generated values

- `CHECK (format_version > 0)`
- `CHECK (size_bytes >= 0)`
- `CHECK (turn_count >= 0)`

---

Previous · [`transcript_turns`](transcript_turns.md)  |  [SQL baseline](../schema.sql)  |  Next · [`post_call_jobs`](post_call_jobs.md)
