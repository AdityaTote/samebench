# Signaling and live control

[Tutor](README.md) / Interface reference

**Status.** Desk admission is the V1 application contract. Tutor signaling shapes, control messages and operations responses below are proposed for testing with the selected browser and server SDKs.

## 1. Request admission from Desk

Call [`POST /api/v1/workspaces/{workspace_id}/sessions`](../samebench-desk/api/sessions.md) with a Desk bearer token, UUID `Idempotency-Key` and optional `initial_instruction`. A 201 returns `session_id`, `workspace_id`, `status`, `budget_seconds` and `voice` inside `data`. Use the exact `voice.signaling_url`. The grant lasts up to 60 seconds within the 90-second setup deadline.

## 2. Exchange a WebRTC offer

`POST /signaling` accepts `Authorization: Bearer <join_token>` and `Content-Type: application/json`. The session description (SDP) negotiates media. The example omits real network candidates.

```json
{"type":"offer","sdp":"v=0\r\n…"}
```

HTTP 200 returns the SDK answer directly.

```json
{"type":"answer","sdp":"v=0\r\n…","pc_id":"peer_example_01"}
```

Validate signature and permitted algorithm, issuer `samebench-desk`, proposed audience `samebench-tutor`, purpose, expiry and signed scope against the live account, workspace and call. Consume the current grant atomically and enforce one peer. Use the [session lock and lease](../database/02-call-lifecycle.md) to consume the grant and claim the peer together. A rejected or late peer cannot advance the call.

| HTTP | Cause | Client action |
| --- | --- | --- |
| 401 | Invalid or expired grant | Renew from Desk while eligible |
| 403 | Wrong owner or scope | Stop and verify the account |
| 409 | Used grant or conflicting session | Check current state before retry |
| 422 | Invalid SDP | Correct the offer |
| 503 | Capacity or dependency unavailable | Back off within the original window |

An example 409 body is `{"error":"GRANT_ALREADY_USED","message":"Request a fresh join token from Desk."}`.

**Optional ICE updates.** Start with a complete offer. Enable `PATCH /signaling` only after peer-bound authentication and process routing are tested. Send `pc_id` and `candidates` with `candidate`, `sdp_mid` and `sdp_mline_index`. Return 200 `{}`. Reject closed and unauthorized peers. A peer ID cannot authorize an update. Never consume the grant twice.

## 3. Control the call

| Message | Direction | Minimum information and effect |
| --- | --- | --- |
| Client-ready / bot-ready | Both peers | Coordinate readiness before opening |
| `playback.segment` | Tutor → browser | `response_id`, one-based `segment`, original `text`, `ssrc`, `start_rtp_timestamp`, `rtp_timestamp`. Sent after the provider completes a sentence and its audio has passed through transport output. |
| `playback.progress` | Browser → Tutor | `response_id`, last fully played `segment`, `ssrc`, observed `rtp_timestamp`. Ignore stale, duplicate or impossible advances. |
| `playback.cancel` | Tutor → browser | `response_id` whose queued playback is invalidated. |
| `call.hangup` | Browser → Tutor | Unique `request_id`. Resolve the session from the peer and calculate usage server-side |
| `call.ended` | Tutor → browser | `status`, `reason` and `duration_seconds` after commit |

On a drop, call `POST /api/v1/sessions/{session_id}/join-token` on Desk with the Desk token and an empty body. Invalidate previous grants and cap expiry at the remaining deadline. A 409 `RECONNECT_EXPIRED` or `SESSION_NOT_JOINABLE` ends the attempt. If closure confirmation was lost, read the session from Desk.

The browser checks the matching receiver SSRC and RTP timestamps from `getSynchronizationSources()` while audio is continuously playing. The end marker includes a conservative allowance for buffered encoder samples. Old clients without RTP evidence cannot confirm played dialogue. Deploy Tutor and web together. Local Chromium tests exercise real WebRTC and synthetic audio. A real Sarvam call and target-browser/network verification remain release checks.

## 4. Private operations

| Route | Expected behavior |
| --- | --- |
| `GET /health` | 200 `{"status":"ok"}` when the process responds, without provider checks |
| `GET /ready` | 200 `{"status":"ready"}` when initialized with database access, local models and capacity. 503 during startup, drain or inability to admit |
| `GET /metrics` | Authorized Prometheus text with aggregate call timings and errors |

Tutor does not consume background jobs. A relay outage can leave events pending while the database and outbox remain usable.
