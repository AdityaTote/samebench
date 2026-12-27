# Plan and usage

[Desk](../README.md) / [API directory](README.md) · [Shared rules](shared.md)

The approved SQL already contains `plans`, `user_entitlements` and `usage_events`. The trial is **1,200 connected seconds across all workspaces**. Use read-only endpoints in V1. Payments, renewals and subscription management stay out of scope.

#### Read the trial allowance

| Field | Contract |
| --- | --- |
| Route | `GET /api/v1/profile/usage` |
| Request headers | `Authorization: Bearer {access_token}` |
| Request body | None |
| 200 JSON | `{"status":"success","message":"Usage loaded.","data":{"plan_code":"trial","plan_name":"Trial","access_mode":"free","voice_limit_seconds":1200,"voice_used_seconds":90,"active_duration_seconds":0,"remaining_seconds":1110,"active_session_id":null,"expires_at":null}}` |
| What Desk does | Read the assignment and subtract both closed use and persisted time in the current call. This estimate reserves no time. |
| Other outcomes | 403 NO_ENTITLEMENT |

#### Read connected-time history

| Field | Contract |
| --- | --- |
| Route | `GET /api/v1/profile/usage/events` |
| Request headers | `Authorization: Bearer {access_token}` |
| Optional query | `limit, cursor, workspace_id, session_id` |
| Request body | None |
| 200 JSON | `{"status":"success","message":"Usage history loaded.","data":{"items":[{"workspace_id":"80000000-0000-4000-8000-000000000002","session_id":"80000000-0000-4000-8000-000000000005","usage_type":"voice_duration","quantity":90,"unit":"seconds","occurred_at":"2026-12-26T09:01:35Z"}],"next_cursor":null}}` |
| What Desk does | List settled voice durations only. Resolve any filter against the signed-in owner and verify that the session belongs to the requested workspace. |
| Other outcomes | 404 NOT_FOUND |

**Allowance data after a 90-second call**

```json
{
  "plan_code": "trial",
  "plan_name": "Trial",
  "access_mode": "free",
  "voice_limit_seconds": 1200,
  "voice_used_seconds": 90,
  "active_duration_seconds": 0,
  "remaining_seconds": 1110,
  "active_session_id": null,
  "expires_at": null
}
```

Remaining time is the plan limit minus settled usage minus the latest active duration, floored at zero. The dashboard may lag the live timer. An expired entitlement can still show unused time. Admission checks expiry separately. If no entitlement exists, return 403 `NO_ENTITLEMENT` for the allowance and call admission.

**Usage history data**

```json
{
  "items": [
    {
      "workspace_id": "80000000-0000-4000-8000-000000000002",
      "session_id": "80000000-0000-4000-8000-000000000005",
      "usage_type": "voice_duration",
      "quantity": 90,
      "unit": "seconds",
      "occurred_at": "2026-12-26T09:01:35Z"
    }
  ],
  "next_cursor": null
}
```

Public history shows one deduplicated voice-duration event per settled call, ordered by occurrence time and event ID descending. Write that event once at closure. The plan trigger settles time but does not insert event rows. Omit deleted workspace details and internal STT, TTS, LLM, OCR and embedding metrics. The entitlement remains authoritative for total usage.

Next · [Agreed V1 decisions and implementation work](acceptance.md)
