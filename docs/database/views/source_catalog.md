# `source_catalog`

[Overview](../README.md) · [Table map](../01-table-map.md) · [Source lifecycle](../03-source-lifecycle.md)

**Use this view for a source list or status poll.** One row describes a non-deleted source in a non-deleted workspace. It separates progress on the latest input from availability of the currently published one.

The view starts from [sources](../tables/sources.md) and [workspaces](../tables/workspaces.md). It joins [source_versions](../tables/source_versions.md) twice, once for the required target and once for the optional ready active version. It left-joins the target’s [ingestion job](../tables/ingestion_jobs.md), so a pending upload can appear before a job exists.

## Result columns

| Column | Type | Meaning |
|---|---|---|
| `workspace_id` | uuid | Required retrieval scope. The service verifies the caller owns this workspace. |
| `source_id` | uuid | Stable source identity, aliased from `sources.id`. |
| `title` | text | Current catalog label. |
| `metadata` | jsonb | Stable source labels, separate from the revision’s extracted metadata. |
| `target_version` | integer | Newest requested revision number. |
| `active_version` | integer | Published pointer, null before first publication. |
| `target_status` | text | Lifecycle state of the requested revision. |
| `input_kind` | text | How the target arrived. |
| `content_type` | text | Detected target category, possibly unknown during intake. |
| `original_url` | text | Submitted URL for the target, if present. Avoid exposing private URL parameters. |
| `original_filename` | text | Target filename when known. |
| `stage` | text | Target job stage. Null if there is no job. |
| `job_status` | text | Target execution status. May be `retry_wait` while the target stays `processing`. |
| `error_code` | text | Optional safe error code from the target job. |
| `is_searchable` | boolean | The active pointer resolves to a ready version. |
| `latest_is_searchable` | boolean | The ready active version also matches the target. |

## Example query

Bind the verified account ID as `$1` and the requested workspace ID as `$2`. An unauthorized workspace yields no rows. The caller should also check account status before serving the result.

```sql
SELECT c.source_id, c.title, c.target_status, c.active_version,
       c.stage, c.job_status, c.error_code,
       c.is_searchable, c.latest_is_searchable
FROM source_catalog AS c
JOIN workspaces AS w ON w.id = c.workspace_id
WHERE w.user_id = $1 AND c.workspace_id = $2
ORDER BY c.title, c.source_id;
```

## How to display a failed replacement

| Target | Active | Searchable | Latest searchable | Suggested UI |
|---|---|---|---|---|
| 1 pending upload | None | False | False | Waiting for upload |
| 1 ready | 1 | True | True | Ready |
| 2 processing | 1 | True | False | Updating. Version 1 is available. |
| 2 failed | 1 | True | False | Update failed. Version 1 is available. |

The view relies on correct publication. It does not count chunks or validate vectors. For a cited answer, fetch actual evidence from [visible_chunks](visible_chunks.md). Target filenames may differ from the source of the current evidence.
