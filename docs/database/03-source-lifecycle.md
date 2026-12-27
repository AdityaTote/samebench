# From a PDF to searchable evidence

[Overview](README.md) · [Previous · Calls](02-call-lifecycle.md) · [Next · Worker reliability](04-worker-reliability.md)

A learner adds *Redis.pdf* mid-call and later replaces it. The voice conversation can continue while ingestion runs. Use the [source catalog](views/source_catalog.md) to display status and [visible chunks](views/visible_chunks.md) to answer questions.

## 1. Separate the identities

| Action | Workspace | Source | Revision number | Version row | Job | Attempt |
|---|---|---|---:|---|---|---:|
| Accept the first Redis PDF | W1 | S1 | 1 | V101 | J1 | 1 |
| Retry a provider timeout | W1 | S1 | 1 | V101 | J1 | 2 |
| Accept an updated Redis PDF | W1 | S1 | 2 | V102 | J2 | 1 |
| Accept a separate Kafka PDF | W1 | S2 | 1 | V103 | J3 | 1 |

S1, V101 and J1 stand for different UUIDs. The retry line shows the same job after an update. The combination `(workspace_id, source_id, version)` identifies one revision. The job’s unique `source_version_id` points to the row ID. Multiple chunks share that version ID and have distinct positive ordinals.

## 2. Register the input

After authorization, Desk creates the source and version in one transaction. For example, use `$1` for the authorized workspace, `$2` for a new source UUID, `$3` for a private upload key and `$4` for the configured retrieval profile `multilingual-e5-base:768:search:v1`. This single statement inserts both records. In a two-statement implementation hold the transaction open until both writes succeed.

```sql
WITH new_source AS (
    INSERT INTO sources (workspace_id, id, title)
    VALUES ($1, $2, 'Redis.pdf')
    RETURNING workspace_id, id, target_version
)
INSERT INTO source_versions
    (workspace_id, source_id, version, input_kind,
     original_filename, object_key, status, embedding_profile)
SELECT workspace_id, id, target_version, 'upload',
       'Redis.pdf', $3, 'pending_upload', $4
FROM new_source
RETURNING id, source_id, version;
```

The target foreign key is initially deferred. It must resolve by commit. The active pointer starts null. A new replacement requires a new revision under a lock on the existing source. Advance the target without changing the current active pointer.

| Origin | Required record | When to enqueue |
|---|---|---|
| File upload | `input_kind = 'upload'` and assigned private key | After verifying the stored object and expected metadata |
| URL | `input_kind = 'url'` and original address | After acceptance, without waiting for a browser upload |
| Paste up to 8,192 UTF-8 bytes | `input_kind = 'paste'` and `inline_text` only | In the transaction storing the text |
| Larger accepted paste | `input_kind = 'paste'` and pinned private object key only | After storing and verifying bytes |

For URLs, validate network access and redirects in the worker. A PDF URL can route to the document processor. The extension is a hint. Pin the object version or snapshot so retries reuse the same bytes.

## 3. Queue and process

Desk marks the accepted version `queued` and records its [job](tables/ingestion_jobs.md) and [outbox request](tables/outbox_events.md) in a single transaction. A duplicate upload-completion request must resolve to the existing job and event. A pending upload can have no job at all.

| Stage stored in the job | Result |
|---|---|
| `acquisition` | Obtain the verified bytes or pinned remote input. |
| `extraction` | Extract text, structural blocks and original positions. |
| `normalization` | Represent different inputs using the same ordered block contract. |
| `cleaning` | Remove noise while preserving the mapping to original evidence. |
| `chunking` | Split at meaningful boundaries and assign stable ordinals. |
| `enrichment` | Prepare context for search and freeze the expected chunk manifest. |
| `embedding` | Produce one validated vector for each planned passage. |
| `indexing` | Stage passage rows and commit matching checkpoints in batches. |
| `validation` | Compare exact IDs, coverage, fingerprints, locations, profile and vectors to the manifest. |
| `publication` | Switch the active version and record the outcome atomically. |

The source version moves from `pending_upload` where applicable to `queued` and `processing`. A scheduled job retry can leave the version in `processing`. A terminal error produces `failed`. Withdrawn or superseded inputs become `cancelled`. Successfully published inputs are `ready` and previously active inputs can become `retired`.

The allowed status names are checked by the database. The service implements the ordering and eligibility rules. The table stores the current stage, while [checkpoints](tables/ingestion_checkpoints.md) identify work that actually finished.

## 4. Publish without exposing partial results

Perform expensive parsing and provider requests outside database transactions. For a batch commit or final publication, lock the source, version and job in that order. Confirm workspace, target, deletion state, current lease, attempt and processing identity. If any check fails, roll back and abandon stale output.

When the validated staged set is complete, retire the old version if present, mark the new version ready with `ready_at`, switch `active_version`, complete the job and write the ready event in one transaction. Acknowledge the delivery after commit. Never switch the pointer at the first successful batch.

| Event | Target | Active | What the learner can use |
|---|---|---|---|
| First upload pending | 1 | Null | No passages yet |
| Version 1 published | 1 | 1 | Version 1 |
| Version 2 processing | 2 | 1 | Version 1 |
| Version 2 failed | 2 | 1 | Version 1, with an update error in the UI |
| Version 3 published | 3 | 3 | Version 3 only |
| Source removed | 3 | Null | No passages |

Clear the active pointer when setting `deleted_at`. Cancel outstanding jobs and recheck deletion before publication. The read views exclude deleted workspaces and sources. Purging S3 objects and dependent data requires a separate retention process.



[Source acceptance](../samebench-desk/api/sources.md) · [Index publication](../samebench-index/publication.md)
