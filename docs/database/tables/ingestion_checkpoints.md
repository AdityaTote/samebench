# `ingestion_checkpoints`

[Database overview](../README.md) · [Table map](../01-table-map.md) · Source ingestion and search

**One row represents** one accepted batch within a job, stage and manifest.

Checkpoints let a replacement worker reuse verified work across extraction and embedding attempts.

- **Writers**  Index.
- **Readers**  Index and recovery process.
- **References**  [`ingestion_jobs`](ingestion_jobs.md)

## Fields

| Column | PostgreSQL type | Nullable | SQL default | Meaning |
|---|---|---|---|---|
| `job_id` | `uuid` | No | — | Parent ingestion job. This ID survives retries. |
| `stage` | `text` | No | — | Pipeline stage whose output was accepted. Use the same names as the job. The field is unrestricted text in this table. |
| `manifest_id` | `text` | No | — | Identifier of the exact pinned processing manifest. A revised manifest invalidates old partial work. |
| `batch_id` | `text` | No | — | Stable batch identifier within the stage and manifest. |
| `artifact_key` | `text` | Yes | — | Private storage key for reusable extraction or normalization output, if any. |
| `fingerprint` | `text` | No | — | Digest of the matching input and processing configuration, used to decide whether the result is reusable. |
| `accepted_ids` | `jsonb` | No | `'[]'` | JSON array of durable output IDs. The service verifies their types and correspondence to the batch. |
| `completed_at` | `timestamptz` | No | `now()` | Commit record for this accepted unit of work. |

## Example of a resumable batch

For job J1, stage `embedding`, manifest M7 and batch B3, persist the staged [chunks](chunks.md) and the checkpoint together. If B4 times out, match M7, fingerprints and IDs before reusing B3.

Changing the attempt alone should not invalidate a successful checkpoint. Including the attempt in the primary key would lose that property. A private artifact must finish uploading before its reference becomes durable. Failed transactions can leave unreferenced objects for later cleanup.

PDF extraction uses `stage='extraction'` and inclusive page ranges such as `1-32` as batch IDs. The manifest ID includes the extractor version and digest of the exact PDF bytes. The checkpoint stores the verified private S3 reference and ordered evidence block IDs. An empty ID list can represent a verified blank range. Retries validate the artifact digest, requested range, complete coverage and accepted IDs before reuse.

## Database rules

### Keys and relationships

- `FOREIGN KEY (job_id) REFERENCES ingestion_jobs(id)`
- `PRIMARY KEY (job_id,stage,manifest_id,batch_id)`

### Additional checks and generated values

- `CHECK (jsonb_typeof(accepted_ids)='array')`

---

Previous · [`ingestion_jobs`](ingestion_jobs.md)  |  [SQL baseline](../schema.sql)  |  Next · [`chunks`](chunks.md)
