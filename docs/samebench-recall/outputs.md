# Transcript archive and learner report

[Recall](README.md) / Independent results

## Archive the conversation

Read finalized turns in ascending `sequence_no`. Preserve IDs, speakers, offsets, interruption flags and citation snapshots. This example shows the verified part of an interrupted answer.

```json
{
  "format_version": 1,
  "session_id": "80000000-0000-4000-8000-000000000005",
  "turns": [{
    "id": "80000000-0000-4000-8000-000000000031",
    "sequence_no": 1,
    "speaker": "agent",
    "content": "The old price can remain in the cache.",
    "start_ms": 400,
    "end_ms": 2410,
    "interrupted": true,
    "citations": [{"source_id":"80000000-0000-4000-8000-000000000003","version":1,"page":4}]
  }]
}
```

1. Serialize deterministic UTF-8 JSON. Measure byte count, SHA-256 checksum and turn count.
2. Upload conditionally to private storage. An example key is `transcripts/{session_id}/v1/{checksum}.json`.
3. Verify the stored bytes, checksum and decoded count before accepting a new or existing object. Quarantine mismatches.
4. Recheck the job lease and session. Commit the object pointer, version when available, verification metadata and completion together. Reconcile unreferenced uploads separately.

Retain the original turns in V1. Any pruning requires an agreed retention policy, tested archive restoration and completed dependent work. Desk uses the same ordered cursor across both storage paths and rechecks source access before exposing references.

## Write a study report

Synthesis reads sealed dialogue independently. Request a concise title, description, summary, key points, detailed Markdown notes, unresolved questions, revision topics, next topics and references. Check each reference against the session and cited edition. Exclude generated speech that never reached playback.

| Part | Example |
| --- | --- |
| Title in `sessions` | Cache-aside and stale reads |
| Summary | We traced why a cached ₹100 price can survive a database update to ₹120. |
| Revision topic | When to invalidate a key |
| Open question | Can a delayed reader restore the old price after deletion? |
| Source | Cache basics, version 1, page 4 |

Under the current job lease and session lock, update the title only when `title_edited_at IS NULL`. A learner edit wins even when it arrives during synthesis. Save the [report](../database/tables/session_artifacts.md) and complete the job in that transaction whether or not the title changed. Preserve a previous valid report if regeneration fails. Keep private assessment in [memory](memory.md). [Desk](../samebench-desk/api/results.md) joins the title into the public report.
