# Sessions and voice tokens

[Desk](../README.md) / [API directory](README.md) · [Shared rules](shared.md)

The first POST goes to Desk with the app bearer token. Its response contains a different, short-lived credential. Next.js presents only that join token to Tutor. Neither opening the workspace nor polling creates a session.

```mermaid
sequenceDiagram
    participant UI as Next.js
    participant D as Desk
    participant DB as PostgreSQL
    participant V as Tutor
    UI->>D: Join Call using the app token
    D->>DB: Check ownership and readiness
    D->>DB: Create session and claim account slot
    DB-->>D: Commit connecting session and budget
    D-->>UI: 201 with signaling URL and 60 second grant
    UI->>V: Authenticate signaling with the join grant
    V->>DB: Verify current session and consume grant
    UI->>V: Establish WebRTC
    V->>DB: Mark active and start connected timer
    V-->>UI: Live audio over WebRTC
```

#### Join Call

| Field | Contract |
| --- | --- |
| Route | `POST /api/v1/workspaces/{workspace_id}/sessions` |
| Request headers | `Authorization: Bearer {access_token}` · `Idempotency-Key: {new_request_uuid}` · `Content-Type: application/json` |
| Request body | `{"initial_instruction":"Quiz me on cache-aside before explaining it."}` |
| 201 JSON | `{"status":"success","message":"Call ready to connect.","data":{"session_id":"80000000-0000-4000-8000-000000000005","workspace_id":"80000000-0000-4000-8000-000000000002","status":"connecting","budget_seconds":1200,"voice":{"signaling_url":"https://tutor.example.com/signaling","join_token":"example-voice-token","expires_in":60}}}` |
| 409 JSON | `{"status":"error","message":"Wait for a searchable source.","data":{"code":"NO_READY_SOURCE"}}` |
| What Desk does | Send {} if no initial instruction is needed. Reserve the account slot, commit the session and issue its voice grant. Use data.voice.signaling_url immediately. |
| Other outcomes | 403 VOICE_LIMIT_REACHED or PLAN_EXPIRED, 409 NO_READY_SOURCE or CALL_IN_PROGRESS |

#### Renew a setup or reconnect grant

| Field | Contract |
| --- | --- |
| Route | `POST /api/v1/sessions/{session_id}/join-token` |
| Request headers | `Authorization: Bearer {access_token}` |
| Request body | None |
| 200 JSON | `{"status":"success","message":"Voice token renewed.","data":{"session_id":"80000000-0000-4000-8000-000000000005","workspace_id":"80000000-0000-4000-8000-000000000002","status":"reconnecting","budget_seconds":1200,"voice":{"signaling_url":"https://tutor.example.com/signaling","join_token":"example-reconnect-token","expires_in":22}}}` |
| What Desk does | Reissue only inside the original setup or reconnect deadline. Here 22 seconds remain. Keep the existing session, budget and elapsed time. Invalidate the previous grant. |
| Other outcomes | 409 RECONNECT_EXPIRED or SESSION_NOT_JOINABLE |

#### List workspace calls

| Field | Contract |
| --- | --- |
| Route | `GET /api/v1/workspaces/{workspace_id}/sessions` |
| Request headers | `Authorization: Bearer {access_token}` |
| Optional query | `limit, cursor` |
| Request body | None |
| 200 JSON | `{"status":"success","message":"Sessions loaded.","data":{"items":[{"session_id":"80000000-0000-4000-8000-000000000005","workspace_id":"80000000-0000-4000-8000-000000000002","title":"Cache-aside and stale reads","status":"ended","created_at":"2026-12-26T09:00:00Z","started_at":"2026-12-26T09:00:05Z","ended_at":"2026-12-26T09:01:35Z","reconnect_until":null,"duration_seconds":90,"budget_seconds":1200,"end_reason":"user_hangup"}],"next_cursor":null}}` |
| What Desk does | Load the most recent calls first. No join credentials are returned. |
| Other outcomes | 404 NOT_FOUND |

#### Read one session

| Field | Contract |
| --- | --- |
| Route | `GET /api/v1/sessions/{session_id}` |
| Request headers | `Authorization: Bearer {access_token}` |
| Request body | None |
| 200 JSON | `{"status":"success","message":"Session loaded.","data":{"session_id":"80000000-0000-4000-8000-000000000005","workspace_id":"80000000-0000-4000-8000-000000000002","title":"Cache-aside and stale reads","status":"ended","created_at":"2026-12-26T09:00:00Z","started_at":"2026-12-26T09:00:05Z","ended_at":"2026-12-26T09:01:35Z","reconnect_until":null,"duration_seconds":90,"budget_seconds":1200,"end_reason":"user_hangup"}}` |
| What Desk does | Read call state, duration and lifecycle timestamps. An ended session can still have unfinished reports. |
| Other outcomes | 404 NOT_FOUND |

**When the learner clicks Join Call**, Next.js sends one authenticated POST with an idempotency key. The optional initial instruction applies to this call only. The calling client must keep the idempotency key until it knows the outcome.

```json
{"initial_instruction": "Quiz me on cache-aside before explaining it."}
```

**201 Created**

```json
{
  "status": "success",
  "message": "Call ready to connect.",
  "data": {
    "session_id": "80000000-0000-4000-8000-000000000005",
    "workspace_id": "80000000-0000-4000-8000-000000000002",
    "status": "connecting",
    "budget_seconds": 1200,
    "voice": {
      "signaling_url": "https://tutor.example.com/signaling",
      "join_token": "example-voice-token",
      "expires_in": 60
    }
  }
}
```

### Admission and handoff

1. Desk verifies ownership, account access and the rule requiring at least one searchable source. Reject an empty catalog with 409 `NO_READY_SOURCE`. An expired assignment or exhausted allowance returns 403 `PLAN_EXPIRED` or `VOICE_LIMIT_REACHED`. Another open call anywhere on the account returns 409 `CALL_IN_PROGRESS`.

2. In one transaction insert the session in `created` state, then update it to `connecting`. The existing `call_plan` trigger claims the account’s single call slot and assigns the available budget. A read of the remaining allowance cannot reserve it. Roll back on rejection. Resolve ambiguous trigger failures against current authorized state before mapping them to an error.

3. **After commit**, Desk signs a short-lived token bound to this learner, workspace and session. Return it to the browser in the Join result. On a signing failure close only that still-current unconsumed setup if no live peer has claimed it. A failed reconnect renewal preserves the original grace deadline. A recovery process must also expire abandoned setup attempts.

4. Next.js authenticates directly to Tutor signaling with the join token, using `Authorization: Bearer {join_token}` over HTTPS. Keep the normal Desk access token out of signaling and the join token out of URLs. Tutor checks the signature, allowed algorithm, issuer, audience, token type, expiry, purpose and live session ownership. Atomically admit a single connection. Reject reused or stale grants.

5. Once WebRTC connects, Tutor marks the row `active`, sets the start time and begins measuring connected time. Token expiry limits admission. It does not cut off a connected call. Audio flows directly between the browser and Tutor. The 60-second grant controls admission only. An established lesson continues up to the remaining account budget.

**Proposed voice token claims** are `iss=samebench-desk`, `aud=samebench-tutor`, `sub=user_id`, `workspace_id`, `session_id`, `scope=voice:join`, `jti`, `iat` and `exp`. Use an explicit voice token type and separate validation rules from Desk access tokens. Desk stores the current `jti` in `sessions.grant_id` with `grant_expires_at` and a fixed `setup_expires_at` during admission. The [grant and lease protocol](../../database/02-call-lifecycle.md) serializes consumption, replacement and abandoned setup recovery. See [JWT best practices](https://www.rfc-editor.org/rfc/rfc8725.html).

### Reconnect and hangup

During an interruption, Tutor checkpoints cumulative duration, pauses the timer, sets `reconnecting` and records a deadline. A 30-second grace period lets Next.js renew access to the same session. Permit renewal only during a live setup window or before `reconnect_until`. Cap token expiry at the applicable deadline. Invalidate previous grants. A reconnect response carries the original budget and current state. Continue from the persisted duration.

A repeated create key resolves to the existing session. During unclaimed setup return 200 with a fresh grant for that session only. A live negotiating peer retains its lease. Treat that claim as already started for request replay. For active, reconnecting or terminal sessions return 409 `SESSION_ALREADY_STARTED` with the owned `session_id` in error data so the UI can reload it. A reconnecting client then calls the join-token endpoint. Never reuse an ended or failed session for a new lesson.

Hangup goes through live signaling. Tutor seals confirmed turns, closes the session, settles time once, records the duration measurement and appends `session.completed` to the outbox in one transaction. A dropped connection waits for the deadline. A recovery process closes abandoned calls at the last confirmed duration. Clients cannot PATCH status or duration.

**Session data** for list and detail views

```json
{
  "session_id": "80000000-0000-4000-8000-000000000005",
  "workspace_id": "80000000-0000-4000-8000-000000000002",
  "title": "Cache-aside and stale reads",
  "status": "ended",
  "created_at": "2026-12-26T09:00:00Z",
  "started_at": "2026-12-26T09:00:05Z",
  "ended_at": "2026-12-26T09:01:35Z",
  "reconnect_until": null,
  "duration_seconds": 90,
  "budget_seconds": 1200,
  "end_reason": "user_hangup"
}
```

Title, timing fields other than creation, budget and end reason can be null before they are known. Session state is one of `created`, `connecting`, `active`, `reconnecting`, `ended` or `failed`. The report has its own lifecycle.

Next · [Transcripts, reports and retrieval](results.md)
