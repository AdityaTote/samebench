# Shared HTTP contract

[Desk](../README.md) / [API directory](README.md)

Health checks use `/api`. Application routes use `/api/v1`. Each endpoint table includes the full path. Replace braces with the actual ID, version or token. The tables show example requests and complete JSON responses. IDs in different examples are illustrative. The optional inputs and failure cases appear beside each operation.

Desk returns three top-level fields. Some walkthroughs show just the inner `data` object. Direct S3 PUT and voice signaling follow their own protocols. Sample tokens, checksums and URLs are abbreviated. Never send them literally.

**Reading the headers** · The browser sets Origin and Cookie automatically. Use the configured web origin and include credentials for cookie flows. Send the application token only to Desk. A missing or expired app token gives 401. Cross-account resource IDs give 404. Error rows list additional cases for each route.

```json
{
  "status": "success",
  "message": "Workspace removed.",
  "data": null
}
```

```json
{
  "status": "error",
  "message": "Check the submitted fields.",
  "data": {
    "code": "VALIDATION_FAILED",
    "fields": [
      {"field": "title", "reason": "Enter a non-empty title."}
    ]
  }
}
```

Use the HTTP status and `data.code` to control the UI. The message can change. Errors carry a stable code and optional field issues. Successful lists return `{"items":[],"next_cursor":null}` inside `data`. An empty list is successful.

| HTTP | Use in Samebench |
| --- | --- |
| 200 OK | Reads, sign-in, updates, successful deletion with JSON and token renewal |
| 201 Created | New account, workspace, upload reservation or call session |
| 202 Accepted | Ingestion request committed for background work |
| 400 Bad Request | Malformed JSON, invalid path or cursor, missing required header, invalid OAuth state |
| 401 Unauthorized | Invalid credentials or missing, expired or revoked authentication |
| 403 Forbidden | Known identity lacks access, account restricted, entitlement expired or exhausted |
| 404 Not Found | Missing, deleted or another learner’s resource. Also used for unknown routes |
| 405 Method Not Allowed | Unsupported method on a known route. Include Allow |
| 409 Conflict | Duplicate account, wrong resource state, competing call or conflicting retry |
| 413 Content Too Large | Body or declared file size over the limit |
| 415 Unsupported Media Type | Wrong request content type or unsupported file format |
| 422 Unprocessable Content | Well-formed input with invalid fields or mismatched upload metadata |
| 429 Too Many Requests | Slow down according to Retry-After |
| 500 Internal Server Error | Unexpected Desk failure |
| 503 Service Unavailable | A required dependency is temporarily unavailable. Include Retry-After when known |

The Google start route returns a URL in a 200 JSON response. The browser navigates to it. A permanent 301 redirect would be inappropriate for a different authorization transaction on each request. See [HTTP semantics](https://www.rfc-editor.org/rfc/rfc9110.html).

### Requests and retries

- Send `Content-Type: application/json` for JSON bodies. Reject unknown write fields. Use UUIDs for IDs, positive integers for source revision numbers, UTC RFC 3339 strings for dates, seconds for durations and milliseconds for transcript offsets. Examples abbreviate credentials, signed URLs and checksums.

- Send `Authorization: Bearer <access_token>` for protected endpoints. Derive the user from the authenticated login. Resolve every source, session, transcript and artifact through an owned, undeleted workspace. Check nested IDs together. Never accept owner, bucket, job state, budget, duration or memory as writable fields.

- PATCH changes only supplied fields. An explicit null clears a nullable field. Empty patches and blank required strings return 422. Return `Cache-Control: no-store` on sensitive responses and `X-Request-ID` for support. Exclude secrets, codes, signed query strings and transcript text from logs.

- Lists accept `?limit=20&cursor=...` with a range of 1–100. Bind opaque cursors to the owner, collection and filter. Order by creation time descending then ID descending, except workspace lists use updated time and transcript turns use ascending sequence. No cursor means the first page.

- Require a UUID `Idempotency-Key` on workspace creation, source creation, upload reservation, replacement and call creation. Reuse the key for the same attempt after a timeout. Scope it to user, method and path. A changed payload returns 409 `IDEMPOTENCY_CONFLICT`. A matching retry resolves to the same IDs and job. Reauthorize before returning current state. Never start another call on replay.

- The retry window is 24 hours. Store the request fingerprint and resource references transactionally, without tokens or signed URLs. Use [idempotency_keys](../../database/tables/idempotency_keys.md) in the same transaction as the business changes. Include avatar reservations in this rule. Upload completion is already keyed by source and revision. For avatar reservations, replay returns a fresh receipt for the same pending key. Keep signed values out of the request ledger.

### Health router

#### Check the HTTP process

| Field | Contract |
| --- | --- |
| Route | `GET /api/health` |
| Request headers | None required |
| Request body | None |
| 200 JSON | `{"status":"success","message":"Desk is running.","data":{"service":"up"}}` |
| What Desk does | Public liveness check. No database, S3 or queue calls. |

#### Check readiness

| Field | Contract |
| --- | --- |
| Route | `GET /api/ready` |
| Request headers | None required |
| Request body | None |
| 200 JSON | `{"status":"success","message":"Desk is ready.","data":{"service":"up","database":"up","rabbitmq":"up"}}` |
| 503 JSON | `{"status":"error","message":"Service temporarily unavailable.","data":{"code":"DEPENDENCY_UNAVAILABLE"}}` |
| What Desk does | Public check of the HTTP process and bounded PostgreSQL and RabbitMQ checks. |
| Other outcomes | 503 DEPENDENCY_UNAVAILABLE |

Both are public. Bound database and broker checks by timeouts. Keep connection strings and internal errors private. A broker outage can make readiness fail while an already running handler successfully commits a job for later dispatch.

Next · [Authentication](authentication.md)
