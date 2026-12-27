# Transcripts, reports and retrieval

[Desk](../README.md) / [API directory](README.md) · [Shared rules](shared.md)

#### Check post-call progress

| Field | Contract |
| --- | --- |
| Route | `GET /api/v1/sessions/{session_id}/post-call` |
| Request headers | `Authorization: Bearer {access_token}` |
| Request body | None |
| 200 JSON | `{"status":"success","message":"Post-call status loaded.","data":{"session_id":"80000000-0000-4000-8000-000000000005","status":"processing","tasks":{"archive_transcript":"completed","conversation_synthesis":"completed","learning_analysis":"retry_wait"}}}` |
| What Desk does | Poll until a terminal result. Display each available output as soon as its task completes. |
| Other outcomes | 404 NOT_FOUND |

#### Read the transcript

| Field | Contract |
| --- | --- |
| Route | `GET /api/v1/sessions/{session_id}/transcript` |
| Request headers | `Authorization: Bearer {access_token}` |
| Optional query | `limit, cursor` |
| Request body | None |
| 200 JSON | `{"status":"success","message":"Transcript loaded.","data":{"items":[{"sequence_no":1,"speaker":"user","content":"What happens after a database update?","start_ms":1200,"end_ms":3700,"interrupted":false,"citations":[]},{"sequence_no":2,"speaker":"agent","content":"The cached value can stay stale until it expires.","start_ms":4200,"end_ms":7500,"interrupted":true,"citations":[{"source_id":"80000000-0000-4000-8000-000000000003","version":1,"page":4}]}],"next_cursor":null}}` |
| What Desk does | Read finalized turns in ascending order. Preserve the same sequence cursor when switching to the verified S3 archive. |
| Other outcomes | 409 SESSION_NOT_FINAL, 503 DEPENDENCY_UNAVAILABLE |

#### Read a session report

| Field | Contract |
| --- | --- |
| Route | `GET /api/v1/sessions/{session_id}/artifacts` |
| Request headers | `Authorization: Bearer {access_token}` |
| Request body | None |
| 200 JSON | `{"status":"success","message":"Report loaded.","data":{"status":"completed","artifact":{"session_id":"80000000-0000-4000-8000-000000000005","title":"Cache-aside and stale reads","description":"A short review of stale cache entries.","summary":"We traced a database write while a cached value was still valid.","key_points":["A TTL can leave a stale-read window."],"detailed_notes_md":"Invalidate the affected key after a successful write.","unresolved_questions":["What if a concurrent read repopulates the cache?"],"revision_topics":["Cache invalidation"],"next_topics":["Concurrent writes"],"source_references":[{"source_id":"80000000-0000-4000-8000-000000000003","version":1,"page":4}]}}}` |
| 200 JSON | `{"status":"success","message":"Report pending.","data":{"status":"pending","artifact":null}}` |
| What Desk does | Return a null artifact while pending or after synthesis fails. The nested status belongs to synthesis. A successful read still has an outer status of success. |
| Other outcomes | 404 NOT_FOUND |

#### List published workspace reports

| Field | Contract |
| --- | --- |
| Route | `GET /api/v1/workspaces/{workspace_id}/artifacts` |
| Request headers | `Authorization: Bearer {access_token}` |
| Optional query | `limit, cursor` |
| Request body | None |
| 200 JSON | `{"status":"success","message":"Reports loaded.","data":{"items":[{"session_id":"80000000-0000-4000-8000-000000000005","title":"Cache-aside and stale reads","description":"A short review of stale cache entries.","summary":"We traced a database write while a cached value was still valid.","key_points":["A TTL can leave a stale-read window."],"detailed_notes_md":"Invalidate the affected key after a successful write.","unresolved_questions":["What if a concurrent read repopulates the cache?"],"revision_topics":["Cache invalidation"],"next_topics":["Concurrent writes"],"source_references":[{"source_id":"80000000-0000-4000-8000-000000000003","version":1,"page":4}]}],"next_cursor":null}}` |
| What Desk does | List completed reports by call creation time, newest first. Use session history to see unfinished calls. |
| Other outcomes | 404 NOT_FOUND |

Use workspace session history for every call, including pending and failed ones. The workspace artifacts list includes published reports only. The individual status endpoint allows a call detail screen to poll at three-second intervals while tasks are outstanding.

**Post-call data**

```json
{
  "session_id": "80000000-0000-4000-8000-000000000005",
  "status": "processing",
  "tasks": {
    "archive_transcript": "completed",
    "conversation_synthesis": "completed",
    "learning_analysis": "retry_wait"
  }
}
```

Project task states from `post_call_jobs`. Before rows exist use `pending` for expected tasks. Live calls and failed setups without dialogue return `not_applicable`. The V1 rule processes ended calls with confirmed dialogue. All failed calls and calls without dialogue skip processing. The completion consumer must apply the same rule.

| Overall state | Rule |
| --- | --- |
| not_applicable | No post-call work is expected |
| pending | Completion committed and no task row exists yet |
| processing | Any expected task remains pending, queued, running or waiting to retry |
| completed | All three tasks completed |
| partial | All are terminal and only some completed |
| failed | All are terminal and none completed |

**Transcript data** comes from sealed turns, with verified private archive fallback after pruning. Both stores use the same sequence cursor. Return 409 `SESSION_NOT_FINAL` while live. A call without confirmed dialogue returns an empty page. A missing archive during a temporary storage outage returns 503.

```json
{
  "items": [
    {
      "sequence_no": 1,
      "speaker": "user",
      "content": "What happens after a database update?",
      "start_ms": 1200,
      "end_ms": 3700,
      "interrupted": false,
      "citations": []
    },
    {
      "sequence_no": 2,
      "speaker": "agent",
      "content": "The cached value can stay stale until it expires.",
      "start_ms": 4200,
      "end_ms": 7500,
      "interrupted": true,
      "citations": [
        {
          "source_id": "80000000-0000-4000-8000-000000000003",
          "version": 1,
          "page": 4
        }
      ]
    }
  ],
  "next_cursor": null
}
```

Only include agent words the learner actually heard. Citation locations can use pages, slides, sections or timestamps. Preserve provenance for inspection. The agent speaks citations when requested or materially needed. Recheck access before resolving source content.

**Artifact data** is available as soon as synthesis finishes, even while archiving or learning analysis retries. Before publication return 200 with `{"status":"pending","artifact":null}` or the current synthesis state. Terminal failure returns `{"status":"failed","artifact":null}`. Pending, failed and unavailable reports never masquerade as missing sessions.

```json
{
  "status": "completed",
  "artifact": {
    "session_id": "80000000-0000-4000-8000-000000000005",
    "title": "Cache-aside and stale reads",
    "description": "A short review of stale cache entries.",
    "summary": "We traced a database write while a cached value was still valid.",
    "key_points": ["A TTL can leave a stale-read window."],
    "detailed_notes_md": "Invalidate the affected key after a successful write.",
    "unresolved_questions": ["What if a concurrent read repopulates the cache?"],
    "revision_topics": ["Cache invalidation"],
    "next_topics": ["Concurrent writes"],
    "source_references": [
      {"source_id":"80000000-0000-4000-8000-000000000003","version":1,"page":4}
    ]
  }
}
```

The artifact list returns these inner objects. Join the title from `sessions`. Description and notes may be null. Return empty arrays when a section has no entries. Keep raw analysis, model prompts, private memory and worker diagnostics internal.

**Knowledge retrieval** runs inside Tutor through `retrieve_knowledge(query, source_ids?)`. Derive the workspace and learner from the admitted session. Intersect any requested sources with authorized active versions in `visible_chunks`. Return bounded passages with locations to the agent. No public vector search, worker callback or raw outbox API is required for this screen.

Next · [Plan and usage](usage.md)
