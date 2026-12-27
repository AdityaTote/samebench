# `chunks`

[Database overview](../README.md) · [Table map](../01-table-map.md) · Source ingestion and search

**One row represents** one independently searchable passage.

A chunk combines citable evidence with semantic and keyword representations. This lets the agent find relevant passages without loading an entire file into a call.

- **Writers**  Index.
- **Readers**  Tutor via visible_chunks, Index during validation.
- **References**  [`source_versions`](source_versions.md)

## Fields

| Column | PostgreSQL type | Nullable | SQL default | Meaning |
|---|---|---|---|---|
| `id` | `uuid` | No | — | Stable UUID assigned in the manifest. The database has no automatic ID default for chunks. Reuse the same ID on replay. |
| `workspace_id` | `uuid` | No | — | Same workspace as the input revision. Apply this scope before ranking. |
| `source_version_id` | `uuid` | No | — | Exact revision from which the evidence was extracted. |
| `ordinal` | `integer` | No | — | Positive position in that revision. Unique together with `source_version_id`. Useful for neighboring passages. |
| `content` | `text` | No | — | Nonblank passage used as evidence. Keep it distinct from added search context. |
| `search_text` | `text` | No | — | Searchable text, possibly enriched with a title or section heading. Drives the generated keyword vector. |
| `token_count` | `integer` | Yes | — | Optional nonnegative token estimate for selecting context under model limits. |
| `locations` | `jsonb` | No | — | Nonempty JSON array of typed source locations. Validate page, slide, section or ordered time ranges in the service. |
| `metadata` | `jsonb` | No | `'{}'` | Passage attributes such as language, section path or derivation details. |
| `input_fingerprint` | `text` | No | — | Stable fingerprint of the actual embedding input and configuration for safe retries. |
| `embedding` | `vector(768)` | No | — | [Multilingual E5 Base](../../samebench-index/processing.md) with normalized 768-dimensional vectors. Validate the profile before writing. |
| `search_vector` | `tsvector` | Yes | Generated | PostgreSQL computes and stores keyword terms from `search_text` using the `simple` configuration. Omit it from writes. |
| `created_at` | `timestamptz` | No | `now()` | When the passage was staged. This timestamp does not establish search availability. |

## Location examples

```json
[{"page":24,"section":"Cache invalidation"},{"page":25,"section":"Cache invalidation"}]
```

For a time-based clip the same column might hold `[{"start_ms":125000,"end_ms":153000}]`. Never invent an exact location for evidence whose position is unknown. YouTube caption locations retain the canonical URL, video ID, language, caption type, provider and original second-based ranges, with millisecond ranges added at publication.

A batch can exist in this table before publication. Query [visible_chunks](../views/visible_chunks.md) to keep partial, retired and deleted material out of retrieval. The baseline has a GIN index for keyword search and a scope index. It defines no approximate vector index. Changing dimensions requires a coordinated schema and re-embedding change.

## Database rules

### Keys and relationships

- `PRIMARY KEY (id)`
- `UNIQUE (source_version_id,ordinal)`
- `FOREIGN KEY (workspace_id,source_version_id) REFERENCES source_versions(workspace_id,id)`

### Additional checks and generated values

- `CHECK (ordinal > 0)`
- `CHECK (btrim(content) <> '')`
- `CHECK (token_count >= 0)`
- `CHECK (jsonb_typeof(locations)='array' AND jsonb_array_length(locations)>0)`
- `search_vector tsvector GENERATED ALWAYS AS (to_tsvector('simple'::regconfig,search_text)) STORED`

### Explicit indexes

- `CREATE INDEX chunks_scope ON chunks(workspace_id,source_version_id)`
- `CREATE INDEX chunks_terms ON chunks USING gin(search_vector)`

---

Previous · [`ingestion_checkpoints`](ingestion_checkpoints.md)  |  [SQL baseline](../schema.sql)  |  Next · [`transcript_turns`](transcript_turns.md)
