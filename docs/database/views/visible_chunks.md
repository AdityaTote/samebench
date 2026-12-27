# `visible_chunks`

[Overview](../README.md) · [Table map](../01-table-map.md) · [Source catalog](source_catalog.md)

**Use this view for Tutor retrieval.** A passage is visible when its version is ready, the source points to that version, and both the source and workspace remain undeleted. A newly staged chunk may exist in [chunks](../tables/chunks.md) without appearing here.

**Authorization is a service responsibility.** The view has no caller identity. Resolve the authenticated learner, verify account status and scope both search branches to the requested workspace and matching embedding profile before limiting results.

## Result columns

The first 13 columns come from `chunks.*`. Four more come from [source_versions](../tables/source_versions.md) and [sources](../tables/sources.md). Select only what the caller needs, especially when the embedding is large.

| Column | Type | Meaning for retrieval |
|---|---|---|
| `id` | uuid | Stable passage identity for ranking, deduplication and citations. |
| `workspace_id` | uuid | Owner-scoped workspace filter. |
| `source_version_id` | uuid | Exact revision underlying the passage. |
| `ordinal` | integer | Passage order within that revision. |
| `content` | text | Citable evidence supplied to the model. |
| `search_text` | text | Search-oriented text, possibly enriched. |
| `token_count` | integer | Context size estimate when available. |
| `locations` | jsonb | Nonempty source positions for citations. |
| `metadata` | jsonb | Passage-specific attributes. |
| `input_fingerprint` | text | Identity check for the embedding input. |
| `embedding` | vector(768) | Representation used by semantic search. |
| `search_vector` | tsvector | Generated representation used by keyword search. |
| `created_at` | timestamptz | Staging time of the passage. |
| `source_id` | uuid | Logical resource for source selection. |
| `version` | integer | Published revision number relative to that resource. |
| `embedding_profile` | text | Paired formatting and model configuration for the query encoder. |
| `title` | text | Current catalog title for attribution. |

## Semantic search

Bind `$1` to the authenticated account, `$2` to the authorized workspace, `$3` to the paired profile and `$4` to its query vector. Use `gemini-embedding-2:768:search:v1`. Tutor explicitly requests 768 dimensions and rejects a wrong width before executing either search. Smaller cosine distances rank first.

```sql
SELECT c.id, c.source_id, c.version, c.title, c.content, c.locations,
       c.embedding <=> $4::vector AS distance
FROM visible_chunks AS c
JOIN workspaces AS w ON w.id = c.workspace_id
WHERE w.user_id = $1 AND c.workspace_id = $2
  AND c.embedding_profile = $3
ORDER BY c.embedding <=> $4::vector, c.id
LIMIT 8;
```

## Keyword search

Here `$4` is a short text query. The `simple` configuration matches the generated column.

```sql
SELECT c.id, c.source_id, c.version, c.title, c.content, c.locations,
       ts_rank_cd(c.search_vector, plainto_tsquery('simple', $4)) AS score
FROM visible_chunks AS c
JOIN workspaces AS w ON w.id = c.workspace_id
WHERE w.user_id = $1 AND c.workspace_id = $2
  AND c.embedding_profile = $3
  AND c.search_vector @@ plainto_tsquery('simple', $4)
ORDER BY score DESC, c.id
LIMIT 8;
```

For source-specific retrieval, include `AND c.source_id = ANY($5::uuid[])` in both branches before ranking. An explicitly empty list should produce no matches. Merge ranked IDs in the application, avoid duplicated neighboring passages, and keep locations attached. Do not directly add raw keyword scores to distances.

Keep citation information available internally. If asked, use the actual page, slide, timestamp or section. A document replacement can change availability between a past answer and a later citation request. Recheck access before revealing historical content.
