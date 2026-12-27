# Sources and ingestion

[Desk](../README.md) / [API directory](README.md) · [Shared rules](shared.md)

> Desk pins the configured [retrieval profile](../../samebench-index/processing.md) on each revision. Only the server selects the profile and storage path.

A source belongs to a **workspace**. A call ID is unnecessary, even for a file added during a call. Use one independent request per source. Five uploads can proceed in parallel and finish in any order.

### Choose the input path

**Files** · PDF, Word, slides, images, video, audio and uploaded text files all use the same three steps. Ask Desk for a presigned URL, PUT the bytes to S3, then confirm the upload with Desk. The first POST cannot enqueue work.

**Links and pasted text** · Send one JSON request to the workspace sources collection. Desk stores the input and enqueues it. A pasted YouTube link follows this path. An uploaded video file follows the file path.

**Three identifiers in one example** · Redis.pdf has a stable source ID. Its first contents are version 1. After verification Desk creates a job ID for the worker. Uploading a revised PDF keeps the same source ID, moves to version 2 and creates another job after confirmation. Retrying the same job changes only its attempt number. This integer version is independent of both API v1 and S3 VersionId.

**What 202 means** · The job and its outgoing event are committed. The relay can now deliver work to RabbitMQ. Search becomes available only after successful publication. A second completion returns the original job with 200.

#### Reserve a source upload

| Field | Contract |
| --- | --- |
| Route | `POST /api/v1/workspaces/{workspace_id}/sources/uploads` |
| Request headers | `Authorization: Bearer {access_token}` · `Idempotency-Key: {new_request_uuid}` · `Content-Type: application/json` |
| Request body | `{"filename":"Redis.pdf","mime_type":"application/pdf","size_bytes":428116,"checksum_sha256":"example-base64-sha256"}` |
| 201 JSON | `{"status":"success","message":"Upload prepared.","data":{"source_id":"80000000-0000-4000-8000-000000000003","version":1,"target_status":"pending_upload","upload":{"method":"PUT","url":"https://storage.example.com/upload?signature=example","headers":{"Content-Type":"application/pdf","x-amz-checksum-sha256":"example-base64-sha256","If-None-Match":"*"},"expires_at":"2026-12-26T09:10:00Z"}}}` |
| What Desk does | For files including PDF, office documents, images, audio and video. Create the source and pending version. Send the file directly to data.upload.url. There is no job yet. |
| Other outcomes | 413 TOO_LARGE, 415 UNSUPPORTED_TYPE |

#### Confirm the file after PUT

| Field | Contract |
| --- | --- |
| Route | `POST /api/v1/sources/{source_id}/versions/{version}/complete` |
| Request headers | `Authorization: Bearer {access_token}` |
| Request body | None |
| 202 JSON | `{"status":"success","message":"Source queued.","data":{"source_id":"80000000-0000-4000-8000-000000000003","version":1,"job_id":"80000000-0000-4000-8000-000000000006","target_status":"queued"}}` |
| 200 JSON | `{"status":"success","message":"Already accepted.","data":{"source_id":"80000000-0000-4000-8000-000000000003","version":1,"job_id":"80000000-0000-4000-8000-000000000006","target_status":"processing"}}` |
| What Desk does | Insert the source_id and integer version returned by the reservation into the path. Verify the stored bytes and commit one job and one outbox event. Only then can ingestion start. |
| Other outcomes | 409 UPLOAD_NOT_FOUND or VERSION_SUPERSEDED, 422 UPLOAD_MISMATCH, 503 DEPENDENCY_UNAVAILABLE |

#### Add a link or pasted text

| Field | Contract |
| --- | --- |
| Route | `POST /api/v1/workspaces/{workspace_id}/sources` |
| Request headers | `Authorization: Bearer {access_token}` · `Idempotency-Key: {new_request_uuid}` · `Content-Type: application/json` |
| URL body | `{"input_kind":"url","url":"https://example.org/redis-notes","title":"Cache strategies"}` |
| Paste body | `{"input_kind":"paste","text":"On a cache miss, load the value from PostgreSQL.","title":"My notes"}` |
| 202 URL JSON | `{"status":"success","message":"Source queued.","data":{"source_id":"80000000-0000-4000-8000-000000000004","version":1,"job_id":"80000000-0000-4000-8000-000000000007","target_status":"queued"}}` |
| 202 Paste JSON | `{"status":"success","message":"Source queued.","data":{"source_id":"80000000-0000-4000-8000-000000000005","version":1,"job_id":"80000000-0000-4000-8000-000000000008","target_status":"queued"}}` |
| What Desk does | Send one of the two bodies. Desk saves the URL or persists the paste first. Each request creates its own source and ingestion job. Neither requires a browser PUT or a completion request. |
| Other outcomes | 413 TOO_LARGE, 422 INVALID_URL or INVALID_TEXT, 503 DEPENDENCY_UNAVAILABLE |

#### Poll the workspace catalog

| Field | Contract |
| --- | --- |
| Route | `GET /api/v1/workspaces/{workspace_id}/sources` |
| Request headers | `Authorization: Bearer {access_token}` |
| Optional query | `limit, cursor` |
| Request body | None |
| 200 JSON | `{"status":"success","message":"Sources loaded.","data":{"items":[{"workspace_id":"80000000-0000-4000-8000-000000000002","source_id":"80000000-0000-4000-8000-000000000003","title":"Redis.pdf","input_kind":"upload","content_type":"document","target_version":1,"target_status":"ready","active_version":1,"is_searchable":true,"latest_is_searchable":true,"stage":"publication","job_status":"completed","error_code":null}],"next_cursor":null}}` |
| What Desk does | Returns one entry per source. Use is_searchable for Join and target_status for the progress indicator. |
| Other outcomes | 404 NOT_FOUND |

#### Inspect one source

| Field | Contract |
| --- | --- |
| Route | `GET /api/v1/sources/{source_id}` |
| Request headers | `Authorization: Bearer {access_token}` |
| Request body | None |
| 200 JSON | `{"status":"success","message":"Source loaded.","data":{"workspace_id":"80000000-0000-4000-8000-000000000002","source_id":"80000000-0000-4000-8000-000000000003","title":"Redis.pdf","input_kind":"upload","content_type":"document","target_version":2,"target_status":"processing","active_version":1,"is_searchable":true,"latest_is_searchable":false,"stage":"embedding","job_status":"running","error_code":null}}` |
| What Desk does | Here the original remains usable while revision 2 is embedding. The latest content is still unavailable. |
| Other outcomes | 404 NOT_FOUND |

#### Rename a source

| Field | Contract |
| --- | --- |
| Route | `PATCH /api/v1/sources/{source_id}` |
| Request headers | `Authorization: Bearer {access_token}` · `Content-Type: application/json` |
| Request body | `{"title":"Redis notes"}` |
| 200 JSON | `{"status":"success","message":"Source updated.","data":{"workspace_id":"80000000-0000-4000-8000-000000000002","source_id":"80000000-0000-4000-8000-000000000003","title":"Redis notes","input_kind":"upload","content_type":"document","target_version":1,"target_status":"ready","active_version":1,"is_searchable":true,"latest_is_searchable":true,"stage":"publication","job_status":"completed","error_code":null}}` |
| What Desk does | Edit the title without changing bytes or starting a job. |
| Other outcomes | 422 VALIDATION_FAILED |

#### Replace source content

| Field | Contract |
| --- | --- |
| Route | `POST /api/v1/sources/{source_id}/versions` |
| Request headers | `Authorization: Bearer {access_token}` · `Idempotency-Key: {new_request_uuid}` · `Content-Type: application/json` |
| File body | `{"input_kind":"upload","filename":"Redis-revised.pdf","mime_type":"application/pdf","size_bytes":428116,"checksum_sha256":"example-base64-sha256"}` |
| Link body | `{"input_kind":"url","url":"https://example.org/redis-notes","title":"Cache strategies"}` |
| 201 File JSON | `{"status":"success","message":"Upload prepared.","data":{"source_id":"80000000-0000-4000-8000-000000000003","version":2,"target_status":"pending_upload","upload":{"method":"PUT","url":"https://storage.example.com/revision-2?signature=example","headers":{"Content-Type":"application/pdf","x-amz-checksum-sha256":"example-base64-sha256","If-None-Match":"*"},"expires_at":"2026-12-26T09:10:00Z"}}}` |
| 202 Link JSON | `{"status":"success","message":"Source queued.","data":{"source_id":"80000000-0000-4000-8000-000000000003","version":2,"job_id":"80000000-0000-4000-8000-000000000009","target_status":"queued"}}` |
| What Desk does | The source ID stays the same. For files repeat PUT and completion using version 2. For URL or paste, use the corresponding add-source body and receive 202 directly. The example alternatives are independent. |
| Other outcomes | 404 NOT_FOUND, 409 IDEMPOTENCY_CONFLICT |

#### Remove a source

| Field | Contract |
| --- | --- |
| Route | `DELETE /api/v1/sources/{source_id}` |
| Request headers | `Authorization: Bearer {access_token}` |
| Request body | None |
| 200 JSON | `{"status":"success","message":"Source removed.","data":null}` |
| What Desk does | Commit the deletion marker, clear the active pointer and cancel unfinished work. Subsequent searches exclude all revisions. Physical cleanup follows retention policy. |
| Other outcomes | 404 NOT_FOUND |

### File upload

**1. Reserve an upload.** Call `POST /api/v1/workspaces/{workspace_id}/sources/uploads` with the request below. Compute the checksum as Base64 of the raw SHA-256 digest. The filename is a label. Desk assigns the private key and stores it on the pending version. The browser uses the signed URL as supplied. It never needs to parse, store or return the key.

Desk stores the expected metadata and creates the source and version together. There is no ingestion job at this stage. Supported upload types include PDF, DOC/DOCX, PPT/PPTX, TXT/Markdown, WebVTT/SRT captions, PNG/JPEG/WebP, MP3/WAV/M4A, and MP4/WebM, subject to the deployment MIME allowlist and configured size limit. Office, PDF, image and media extraction require the corresponding Index processors.

```json
{
  "filename": "Redis.pdf",
  "mime_type": "application/pdf",
  "size_bytes": 428116,
  "checksum_sha256": "example-base64-sha256"
}
```

**201 Created**

```json
{
  "status": "success",
  "message": "Upload prepared.",
  "data": {
    "source_id": "80000000-0000-4000-8000-000000000003",
    "version": 1,
    "target_status": "pending_upload",
    "upload": {
      "method": "PUT",
      "url": "https://storage.example.com/upload?signature=example",
      "headers": {
        "Content-Type": "application/pdf",
        "x-amz-checksum-sha256": "example-base64-sha256",
        "If-None-Match": "*"
      },
      "expires_at": "2026-12-26T09:10:00Z"
    }
  }
}
```

**2. PUT raw bytes to S3.** The browser copies the headers from the reservation response. The upload URL already contains the signature. Show transfer progress locally and configure bucket CORS for the required method and headers.

| Field | Contract |
| --- | --- |
| Route | `PUT {data.upload.url}` |
| Request headers | `{"Content-Type":"application/pdf","x-amz-checksum-sha256":"example-base64-sha256","If-None-Match":"*"}` |
| Request body | Raw file bytes. Do not wrap them in JSON or multipart form data. |
| Response | S3 success is HTTP 200 with an empty body. There is no Desk JSON envelope. |
| What S3 does | Stores the signed object. This step cannot queue ingestion. |

Use the matching Content-Type from the reservation for a photo or other media. Do not send app credentials or cookies to S3. For a known failed PUT, fix the error and retry before confirming. If a network failure leaves success uncertain, completion lets Desk check the object. If absent and the URL has expired, repeat the reservation with the same idempotency key to sign the original pending revision again.

**3. Confirm the exact revision.** After S3 succeeds, call `POST /api/v1/sources/80000000-0000-4000-8000-000000000003/versions/1/complete`. Copy the source ID and version from step 1. Send the login bearer token and no body. The version in the URL prevents a delayed confirmation for the first PDF from accidentally starting a job for its replacement.

Desk looks up the owned revision. If already accepted, return its existing job. Otherwise verify the stored object using HEAD with checksum retrieval, compare size, expected MIME metadata and checksum, and pin the verified S3 version or immutable snapshot. A presigned URL can be reused until expiry, so use a unique key per revision and sign the create-only condition. The worker still validates file signatures and actual content. See [Amazon S3 presigned URLs](https://docs.aws.amazon.com/AmazonS3/latest/userguide/using-presigned-url.html).

After the remote check, lock and recheck source ownership, deletion, current target and pending state. In one PostgreSQL transaction set the target to `queued`, insert the unique `ingestion_jobs` row and insert a deduplicated `source.ingestion.v1` outbox event. Commit before returning 202. The relay publishes to RabbitMQ with confirms. Redelivery must resolve to the same job.

**202 Accepted**

```json
{
  "status": "success",
  "message": "Source queued.",
  "data": {
    "source_id": "80000000-0000-4000-8000-000000000003",
    "version": 1,
    "job_id": "80000000-0000-4000-8000-000000000006",
    "target_status": "queued"
  }
}
```

On a replay, use the same data shape with the actual status. Missing bytes return 409 `UPLOAD_NOT_FOUND`, a stale pending revision returns 409 `VERSION_SUPERSEDED`, and mismatched metadata returns 422 `UPLOAD_MISMATCH`. No new job is created. Return 503 for an unavailable store. If a bad object already occupies the key, submit a replacement revision.

### URLs, YouTube and pasted notes

Use the same workspace source collection with one of the following bodies. A URL requires an absolute public HTTP or HTTPS address. Desk validates the input, and the worker checks network destinations and redirects before fetching. YouTube uses the URL path and the appropriate processor. A linked PDF can still use document extraction.

```json
{
  "input_kind": "url",
  "url": "https://example.org/redis-notes",
  "title": "Cache strategies"
}
```

```json
{
  "input_kind": "paste",
  "text": "On a cache miss, load the value from PostgreSQL.",
  "title": "My notes"
}
```

### How each input becomes a job

The optional title defaults to the hostname or “Pasted notes”. Reject blank text with 422. Reject more than 100,000 Unicode code points with 413. Measure the accepted text as UTF-8 before normalization. The **8 KiB** cutoff is 8,192 bytes. Clients use the same endpoint for both paste sizes.

| Input | Persistence before queueing | Worker acquisition |
| --- | --- | --- |
| URL, including YouTube | Store the original address in `source_versions.original_url` with the source and version. | Fetch the validated public resource and pin a snapshot for retries. |
| Paste up to and including 8,192 bytes | Store the original text in `source_versions.inline_text`. Keep the object key null. | Read this exact revision directly. No S3 request. |
| Paste above 8,192 bytes within the limit | Desk writes a private UTF-8 text object to S3 and records its key, byte count, checksum and pinned version. | Read the pinned object through the text processor. |
| Uploaded file, including a tiny .txt | Browser PUT followed by verified completion. | Fetch the verified bytes and detect the format. |

For example, 8,192 ASCII characters fit inline. The next ASCII character moves the paste to S3. A short-looking multilingual note can also exceed the byte threshold. Preserve the original characters and line breaks for citations.

**One queueing rule** · For a URL or small paste, insert the source, version, queued job and outbox event together. For a large paste, finish the S3 write before committing these records. An upload failure cannot create a job. Reconcile orphan objects if the transaction fails. Publish only IDs, version and delivery metadata to RabbitMQ. Never put raw text, file bytes or signed URLs in the message.

**Input validation.** A paste has exactly one of `inline_text` or a nonblank object key. An upload always uses a private key. A URL requires an original address and may acquire a snapshot. Keep raw text out of public metadata.

Index reads the [authorized revision](../../samebench-index/acquisition.md) and routes both paste representations through the same text processor. The browser sends the same request shape for either size.

For replacement, lock the source and advance the integer target version. Use the same URL or paste body, or the file metadata body plus `"input_kind":"upload"`. Keep the last published version available until the replacement passes validation. A worker retry keeps the original revision and job. New content gets a new revision.

### Polling and Join Call

Poll the workspace collection **once every three seconds** while any target is queued or processing. For multiple pages, refresh pages with pending items or query the affected source IDs individually. Avoid overlapping requests. Honor Retry-After and back off on temporary failures. Resume pending work after refresh. Stop on terminal states, navigation or deletion. A pending upload awaits the browser’s completion request.

**Source data during a replacement**

```json
{
  "workspace_id": "80000000-0000-4000-8000-000000000002",
  "source_id": "80000000-0000-4000-8000-000000000003",
  "title": "Redis.pdf",
  "input_kind": "upload",
  "content_type": "document",
  "target_version": 2,
  "target_status": "processing",
  "active_version": 1,
  "is_searchable": true,
  "latest_is_searchable": false,
  "stage": "embedding",
  "job_status": "running",
  "error_code": null
}
```

| Catalog state | Frontend behavior |
| --- | --- |
| First upload pending, queued or processing | Show progress. No usable passages from this source |
| At least one source has `is_searchable=true` | Enable Join Call for this workspace, subject to account access |
| Replacement running or failed with an active version | Keep Join available. Identify the older version still in use |
| First revision failed or cancelled | Stop polling that source and offer replacement or removal |
| Source deleted | Remove it from the list and future retrieval |

Read from `source_catalog` after ownership checks. Target statuses are `pending_upload`, `queued`, `processing`, `ready`, `failed`, `cancelled` and `retired`. Job status can be `queued`, `running`, `retry_wait`, `completed`, `failed` or `cancelled`. Stage, job status, content type, active version and error code can be null. Expose sanitized errors only.

Index proceeds through acquisition, extraction, normalization, cleaning, chunking, enrichment, embedding, indexing, validation and publication. Embedding alone never unlocks the first call. Only atomic publication makes passages visible in `visible_chunks`. On deletion, clear the active pointer, cancel outstanding jobs and block stale publication. Mid-call additions use this same flow without restarting the call.

### What happens when a source is removed?

**Search stops as soon as the deletion transaction commits.** The existing PostgreSQL search views already support this. No second embedding job or index rebuild is needed to hide the source.

1. Desk locks the owned source, sets `deleted_at`, clears `active_version` and cancels nonterminal target work in one transaction. Keep the target reference valid. Return 200 after commit. A later read of the deleted source returns 404.

2. Both vector and keyword queries read `visible_chunks`. Deleted sources disappear from fresh queries and from `source_catalog`. Tutor must refresh cached source lists, discard stale retrieved passages and recheck scope before using results already in flight. Already spoken words and historical transcript entries remain historical facts.

3. An old RabbitMQ delivery may still arrive. Index checks the deletion marker, target revision and lease before each batch and again under lock before publication. Discard obsolete work, release resources and acknowledge the obsolete delivery. A late ready event cannot restore visibility.

4. A scheduled cleanup task in Index can later remove expired chunk rows, checkpoints and private S3 versions according to retention. Deleting chunk rows also removes their searchable vector and keyword entries. Use bounded, repeatable batches. Preserve referenced records and historical usage. A dedicated queue is optional if cleanup volume warrants one.

**Temporary exclusion** · To keep a document indexed but skip it during a call, filter retrieval to the authorized selected source IDs. This is different from removing the document. V1 has no persistent pause or unindex-and-keep-original route. Such a feature would need an explicit state, a resume action and a retention decision.

Next · [Sessions and voice tokens](sessions.md)
