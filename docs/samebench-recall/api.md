# Recall messages and HTTP routes

[Recall](README.md) / Interface reference

## Completion from Tutor

The relay publishes to `samebench.events` with proposed routing key `session.completed.v1`. The AMQP message ID is the outbox UUID. Copy the originating `correlation_id` from the completion message into each task outbox row and its retries.

```json
{
  "event_type": "session.completed",
  "aggregate_id": "80000000-0000-4000-8000-000000000005",
  "deduplication_key": "session.completed:80000000-0000-4000-8000-000000000005",
  "payload": {"version": 1, "session_id": "80000000-0000-4000-8000-000000000005"}
}
```

The two session identifiers must agree. Check that the session is sealed, ended, accessible and contains confirmed dialogue. Skip verified duplicates and ineligible calls. Flag conflicting evidence for investigation.

## Proposed task delivery

Use `samebench.work` and `recall.task.v1`. Each attempt has its own dispatch. This example represents one of three independent jobs.

```json
{
  "event_type": "recall.task",
  "aggregate_id": "80000000-0000-4000-8000-000000000021",
  "deduplication_key": "recall:80000000-0000-4000-8000-000000000021:1",
  "payload": {
    "version": 1,
    "job_id": "80000000-0000-4000-8000-000000000021",
    "task_type": "learning_analysis",
    "session_id": "80000000-0000-4000-8000-000000000005",
    "attempt": 1
  }
}
```

Check the job ID, session, task type and attempt against PostgreSQL. Check `last_event_id` and claim eligible work. Keep terminal errors on the individual job. Record invalid envelopes without a trusted job in [worker_failures](../database/tables/worker_failures.md). Commit before ACK. See the [delivery rules](../contracts.md).

## Results through Desk

Desk derives overall state for `GET /api/v1/sessions/{session_id}/post-call`. It also exposes [transcript and artifact reads](../samebench-desk/api/results.md).

| State | Meaning |
| --- | --- |
| `not_applicable` | Live, failed or empty session |
| `pending` | Eligible session awaiting job creation |
| `processing` | Jobs exist with work outstanding, including a delayed retry |
| `completed` | All three succeeded |
| `partial` | All terminal and some succeeded |
| `failed` | All terminal and none succeeded |

A live transcript request returns 409. Pending or failed synthesis can return HTTP 200 with a null artifact. Inspect task state to tell them apart. The workspace list contains only published reports.

## Internal HTTP

Recall serves authenticated `GET /health`, `GET /ready` and `GET /metrics` under the [private worker contract](../worker-operations.md). Failed analysis of one lesson does not by itself make the worker unhealthy.
