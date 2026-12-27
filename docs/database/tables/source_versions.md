# `source_versions`

[Database overview](../README.md) · [Table map](../01-table-map.md) · Source ingestion and search

**One row represents** one pinned input revision.

A version separates the immutable resource being processed from the mutable catalog entry. Its identity fixes the processing input, while status, coverage and artifact references accumulate as work completes.

- **Writers**  Desk registers input. Index records processing results.
- **Readers**  Desk status UI, ingestion jobs and retrieval views.
- **References**  [`sources`](sources.md)
- **Referenced by**  [`sources`](sources.md), [`ingestion_jobs`](ingestion_jobs.md), [`chunks`](chunks.md), [`usage_events`](usage_events.md)

## Fields

| Column | PostgreSQL type | Nullable | SQL default | Meaning |
|---|---|---|---|---|
| `id` | `uuid` | No | `gen_random_uuid()` | UUID for this exact revision. Jobs and chunks reference this ID. |
| `workspace_id` | `uuid` | No | — | Must match the parent source’s workspace. Also scopes job and chunk foreign keys. |
| `source_id` | `uuid` | No | — | The logical source that owns this revision. |
| `version` | `integer` | No | — | Positive sequence number within the source. Two documents may both have version 1. |
| `input_kind` | `text` | No | — | How the input arrived. Allowed values are `upload`, `url` and `paste`. |
| `original_url` | `text` | Yes | — | Submitted resource address. Required and nonblank for `url` and absent for other input kinds. |
| `original_filename` | `text` | Yes | — | Original display filename, if known. Never treat it as an authorized storage path. |
| `inline_text` | `text` | Yes | — | Original UTF-8 paste up to 8,192 bytes. Other input kinds must leave it null. |
| `object_key` | `text` | Yes | — | Private object location. Required for uploads and object-backed pastes. Inline pastes leave it null. A URL may acquire a stored copy too. |
| `object_version` | `text` | Yes | — | Storage provider version for the pinned bytes, when available. Independent of the source’s revision number. |
| `content_type` | `text` | Yes | — | Detected processor category. May remain null until validation. Values are `document`, `website`, `youtube`, `image`, `audio`, `video` and `text`. |
| `mime_type` | `text` | Yes | — | Verified media type when known, for example `application/pdf`. |
| `extension` | `text` | Yes | — | Filename suffix hint such as `pdf`. Can be absent on links or pasted text. |
| `size_bytes` | `bigint` | Yes | — | Nonnegative input size after verification, in bytes. |
| `content_hash` | `text` | Yes | — | Digest used to verify input consistency across attempts. This field has no uniqueness requirement. |
| `metadata` | `jsonb` | No | `'{}'` | Revision-specific details such as page count, language or extraction warnings. Validate its shape in the worker. |
| `status` | `text` | No | — | Availability state of this revision. See the source lifecycle for all seven values. |
| `snapshot_ref` | `text` | Yes | — | Private reference to frozen input or extraction material for reproducible retry. |
| `manifest_ref` | `text` | Yes | — | Reference to the pinned processing recipe, expected chunk IDs, order and fingerprints. |
| `coverage` | `jsonb` | No | `'{}'` | Record of successfully extracted regions, gaps and approved exceptions. Validate before publication. |
| `embedding_profile` | `text` | No | — | Identifier of the paired embedding configuration. Include enough revision information to reproduce query formatting and vector width. |
| `created_at` | `timestamptz` | No | `now()` | Time this revision was registered. |
| `ready_at` | `timestamptz` | Yes | — | Publication time. Required when the state is `ready`. |

## Three identifiers for one PDF

A stable catalog entry S1 may have revision number 2 with row ID V102. Use S1 for the UI entry, 2 for the source pointers, and V102 to join jobs and chunks. S1 and V102 stand for UUIDs.

A PDF discovered at a URL can have `input_kind = 'url'` and `content_type = 'document'`. Pin the downloaded content for retries. Desk measures pasted notes in UTF-8 bytes before normalization. Store small pastes inline and larger ones as private objects. Existing object-backed pastes of any valid size remain readable.

**Service rule.** The status constraint checks allowed names. Workers must still guard transitions, stop obsolete attempts and start a new revision if the input or processing recipe changes. See [source lifecycle](../03-source-lifecycle.md).

## Database rules

### Keys and relationships

- `PRIMARY KEY (id)`
- `FOREIGN KEY (workspace_id,source_id) REFERENCES sources(workspace_id,id)`
- `UNIQUE (workspace_id,source_id,version)`
- `UNIQUE (workspace_id,id)`

### Additional checks and generated values

- `CHECK (inline_text IS NULL OR (inline_text ~ '[^[:space:]]' AND octet_length(inline_text) <= 8192))`
- `CHECK (version > 0)`
- `CHECK (input_kind IN ('upload','url','paste'))`
- `CHECK (content_type IN ('document','website','youtube','image','audio','video','text'))`
- `CHECK (size_bytes >= 0)`
- `CHECK (status IN ('pending_upload','queued','processing','ready','failed','cancelled','retired'))`
- `CHECK (CASE input_kind WHEN 'url' THEN nullif(btrim(original_url),'') IS NOT NULL AND inline_text IS NULL WHEN 'upload' THEN original_url IS NULL AND inline_text IS NULL AND nullif(btrim(object_key),'') IS NOT NULL WHEN 'paste' THEN original_url IS NULL AND ((inline_text IS NOT NULL AND object_key IS NULL) OR (inline_text IS NULL AND nullif(btrim(object_key),'') IS NOT NULL)) ELSE false END)`
- `CHECK (status <> 'ready' OR ready_at IS NOT NULL)`

---

Previous · [`sources`](sources.md)  |  [SQL baseline](../schema.sql)  |  Next · [`ingestion_jobs`](ingestion_jobs.md)
