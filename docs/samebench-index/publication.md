# Publication and recovery

[Index](README.md) / Source lifecycle

An embedding response is an intermediate result. A revision becomes searchable only after Index validates the complete set and switches the active pointer.

| Moment | Target and status | Active | Searchable | Latest searchable |
| --- | --- | ---: | --- | --- |
| First reservation | 1 · pending_upload | — | No | No |
| First publication | 1 · ready | 1 | Yes | Yes |
| Replacement staged | 2 · processing | 1 | Yes | No |
| Replacement fails | 2 · failed | 1 | Yes | No |
| Corrected replacement succeeds | 3 · ready | 3 | Yes | Yes |
| Removed source | Hidden from catalog | — | No | No |

## Publication gate

Compare staged IDs, ordinals, fingerprints, references, profile and vectors to the frozen manifest. Confirm that evidence is usable. A verified blank page is acceptable. The proposed conservative policy blocks a missing substantive page. Optional visual analysis can be omitted if sufficient text exists and the limitation is recorded.

Lock the source, revision and job in order. Check ownership, workspace visibility, deletion, target, attempt and lease. Retire the previous active revision, mark the target ready with `ready_at`, switch `active_version`, complete the job and insert the ready event together. Roll back on any failed guard. ACK only after commit.

## Recovery rules

| Condition | Action |
| --- | --- |
| Duplicate delivery | Check attempt and lease. Skip verified completed work |
| PDF extraction fails mid-document | Reuse complete ranges for the same job, input digest and extraction version. Retry missing ranges. Do not freeze a manifest with incomplete coverage |
| Provider timeout halfway through | Reuse matching checkpoints for the same manifest and fingerprint. Reprocess missing work |
| Lease lost | Discard late results. Recovery acquires a higher generation |
| Revision 3 supersedes revision 2 | Cancel obsolete work and prevent a late publication |
| Source or workspace deleted | Recheck visibility before writes. Hide immediately and apply retention policy separately |
| Corrupt or encrypted file | Save an actionable error and request corrected input |
| Invalid provider configuration | Pause affected processing and alert. Avoid retrying every document blindly |

Use one scheduler for delayed delivery. The proposed backoff ceilings after attempts 1, 2 and 3 are 10, 20 and 40 seconds with jitter. Honor a longer provider delay within the overall deadline. Commit retry state and the due outbox entry before ACK. Record permanent failure on the job before ACK. Preserve the last active revision. Follow [controlled replay](../database/04-worker-reliability.md) after resolving the cause and rechecking access. For corrected content use a fresh revision and job.

For a replay that must extract again, verify the `extraction` checkpoints for the job under one matching `manifest_id`. Their inclusive `batch_id` ranges must cover page 1 through the count reported by the sandbox, with no gaps or overlaps. Check the referenced S3 batch digests, ranges, coverage and accepted block IDs. Verified blank pages may have no chunks, so citation counts alone cannot prove coverage. After publication, confirm the job is `completed`, the target revision is `ready` and active, and all its extraction checkpoints predate publication.

[Database lifecycle](../database/03-source-lifecycle.md) · [Worker reliability](../database/04-worker-reliability.md)
