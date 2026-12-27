# Recall architecture

[Recall](README.md) / Post-call processing

Recall starts after Tutor commits a sealed, ended session with confirmed dialogue. A temporary disconnect keeps the call alive. Failed or empty calls require no jobs. Unresolved turns in an apparently sealed session need repair.

```mermaid
flowchart TD
    C["session.completed"] --> E{"Eligible sealed session?"}
    E -->|"No"| N["Skip ineligible or flag for repair"]
    E -->|"Yes"| J["Commit three jobs and dispatch events"]
    J --> A["Archive transcript"]
    J --> S["Synthesize report"]
    J --> L["Assess learning"]
    A --> O["Private JSON and archive metadata"]
    S --> R["Report and session title"]
    L --> M["Markdown learning record"]
```

## Schedule once

Resolve the session, account and live workspace. Create one `post_call_jobs` row per missing task type and one dispatch event per new job. Commit before acknowledging the completion event. The unique pair `(session_id, task_type)` protects against duplicate delivery.

## Independent outcomes

| Task | Main input | External work | Successful commit |
| --- | --- | --- | --- |
| `archive_transcript` | Ordered finalized turns | Private S3 upload and verification | Archive metadata plus completion |
| `conversation_synthesis` | Original turns and lesson context | Learner-facing model request | Report, title and completion |
| `learning_analysis` | Learner evidence and fresh memory | Separate assessment request | Validated memory changes, if any, plus completion |

Run the completion consumer and bounded task consumers within Recall. The proposed Python stack uses asyncio, aio-pika, asyncpg, aioboto3, HTTPX and Pydantic. Give storage and model requests separate concurrency limits. Both model tasks can start from PostgreSQL before the archive exists.

Configure independent synthesis and analysis models, reasoning settings and generation limits in `recall/config/config.toml`. Begin with regular `sarvam-105b` over non-streaming HTTPS as a design candidate, reasoning off for synthesis and on for analysis. Validate results on representative English, Hindi and mixed-language lessons. If a lesson exceeds the available context, split at turn boundaries and preserve evidence IDs while merging. Flag incomplete coverage. A long lesson or retry can require more than two requests.

## Partial failure

If the archive and report succeed while analysis enters `retry_wait`, Desk can return the transcript and report immediately. The overall status remains `processing` until analysis settles. A terminal analysis failure then yields `partial`. Tutor uses the last committed memory. See [status projection](api.md).

Protect every result with a current lease and fresh access check. Record measured input and output tokens separately. A new provider request can incur another measurement without consuming learner time. [Shared retry rules](../contracts.md) apply per task.
