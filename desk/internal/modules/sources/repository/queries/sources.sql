-- name: CheckOwnedWorkspace :one
SELECT id
FROM workspaces
WHERE id = $1 AND user_id = $2 AND deleted_at IS NULL;

-- name: InsertSource :one
INSERT INTO sources (id, workspace_id, title, target_version)
VALUES ($1, $2, $3, 1)
RETURNING id, workspace_id, title, target_version, created_at;

-- name: InsertUploadSourceVersion :one
INSERT INTO source_versions (
  workspace_id, source_id, version, input_kind, original_filename,
  object_key, content_type, mime_type, extension, size_bytes, content_hash,
  status, embedding_profile
) VALUES (
  $1, $2, $3, 'upload', $4,
  $5, $6, $7, $8, $9, $10,
  'pending_upload', $11
)
RETURNING id, version, object_key, mime_type, size_bytes, content_hash, status;

-- name: InsertURLSourceVersion :one
INSERT INTO source_versions (
  workspace_id, source_id, version, input_kind, original_url,
  status, embedding_profile
) VALUES (
  $1, $2, $3, 'url', $4,
  'queued', $5
)
RETURNING id, version, status;

-- name: InsertPasteSourceVersion :one
INSERT INTO source_versions (
  workspace_id, source_id, version, input_kind, inline_text,
  object_key, object_version, content_type, mime_type, extension, size_bytes, content_hash,
  status, embedding_profile
) VALUES (
  $1, $2, $3, 'paste', $4,
  $5, $6, 'text', 'text/plain', '.txt', $7, $8,
  'queued', $9
)
RETURNING id, version, status;

-- name: InsertIngestionJob :one
INSERT INTO ingestion_jobs (workspace_id, source_version_id, stage, status, attempt, max_attempts, last_event_id)
VALUES ($1, $2, 'acquisition', 'queued', 1, 4, $3)
RETURNING id, status;

-- name: InsertOutboxEvent :exec
INSERT INTO outbox_events (id, event_type, aggregate_id, correlation_id, deduplication_key, exchange_name, routing_key, payload)
VALUES ($1, $2, $3, $4, $5, $6, $7, $8);

-- name: GetOwnedSourceForUpdate :one
SELECT s.id, s.workspace_id, s.title, s.target_version, s.active_version
FROM sources s
JOIN workspaces w ON w.id = s.workspace_id AND w.deleted_at IS NULL
WHERE s.id = $1 AND w.user_id = $2 AND s.deleted_at IS NULL
FOR UPDATE OF s;

-- name: UpdateSourceTargetVersion :exec
UPDATE sources
SET target_version = $2,
    updated_at = clock_timestamp()
WHERE id = $1 AND deleted_at IS NULL;

-- name: UpdateSourceTitle :exec
UPDATE sources
SET title = $2,
    updated_at = clock_timestamp()
WHERE id = $1 AND deleted_at IS NULL;

-- name: GetOwnedSourceVersion :one
SELECT sv.id, sv.workspace_id, sv.source_id, sv.version, sv.input_kind,
       sv.object_key, sv.object_version, sv.mime_type, sv.size_bytes, sv.content_hash,
       sv.status, s.target_version,
       j.id AS job_id
FROM source_versions sv
JOIN sources s ON s.id = sv.source_id AND s.workspace_id = sv.workspace_id AND s.deleted_at IS NULL
JOIN workspaces w ON w.id = s.workspace_id AND w.deleted_at IS NULL
LEFT JOIN ingestion_jobs j ON j.source_version_id = sv.id
WHERE sv.source_id = $1 AND sv.version = $2 AND w.user_id = $3;

-- name: MarkSourceVersionQueued :exec
UPDATE source_versions
SET status = 'queued',
    object_version = $2
WHERE id = $1 AND status = 'pending_upload';

-- name: GetSourceCatalogItem :one
SELECT sc.workspace_id, sc.source_id, sc.title, sc.input_kind, sc.content_type,
       sc.target_version, sc.target_status, sc.active_version,
       sc.is_searchable::boolean AS is_searchable, sc.latest_is_searchable::boolean AS latest_is_searchable,
       sc.stage, sc.job_status, sc.error_code
FROM source_catalog sc
JOIN workspaces w ON w.id = sc.workspace_id AND w.deleted_at IS NULL
WHERE sc.source_id = $1 AND w.user_id = $2;

-- name: ListSourceCatalogFirst :many
SELECT sc.workspace_id, sc.source_id, sc.title, sc.input_kind, sc.content_type,
       sc.target_version, sc.target_status, sc.active_version,
       sc.is_searchable::boolean AS is_searchable, sc.latest_is_searchable::boolean AS latest_is_searchable,
       sc.stage, sc.job_status, sc.error_code,
       s.created_at
FROM source_catalog sc
JOIN sources s ON s.id = sc.source_id AND s.workspace_id = sc.workspace_id
JOIN workspaces w ON w.id = sc.workspace_id AND w.deleted_at IS NULL
WHERE sc.workspace_id = $1 AND w.user_id = $2
ORDER BY s.created_at DESC, sc.source_id DESC
LIMIT $3;

-- name: ListSourceCatalogAfter :many
SELECT sc.workspace_id, sc.source_id, sc.title, sc.input_kind, sc.content_type,
       sc.target_version, sc.target_status, sc.active_version,
       sc.is_searchable::boolean AS is_searchable, sc.latest_is_searchable::boolean AS latest_is_searchable,
       sc.stage, sc.job_status, sc.error_code,
       s.created_at
FROM source_catalog sc
JOIN sources s ON s.id = sc.source_id AND s.workspace_id = sc.workspace_id
JOIN workspaces w ON w.id = sc.workspace_id AND w.deleted_at IS NULL
WHERE sc.workspace_id = $1 AND w.user_id = $2
  AND (s.created_at, sc.source_id) < (sqlc.arg(created_at)::timestamptz, sqlc.arg(source_id)::uuid)
ORDER BY s.created_at DESC, sc.source_id DESC
LIMIT sqlc.arg(page_limit);

-- name: CancelSourceJobs :exec
UPDATE ingestion_jobs
SET status = 'cancelled',
    lease_owner = NULL,
    lease_until = NULL,
    next_attempt_at = NULL,
    updated_at = clock_timestamp()
WHERE source_version_id IN (
  SELECT sv.id FROM source_versions sv WHERE sv.source_id = $1 AND sv.workspace_id = $2
)
AND status IN ('queued', 'running', 'retry_wait');

-- name: CancelSourceVersions :exec
UPDATE source_versions
SET status = 'cancelled'
WHERE source_id = $1 AND workspace_id = $2
  AND status IN ('pending_upload', 'queued', 'processing');

-- name: SoftDeleteSource :exec
UPDATE sources
SET deleted_at = clock_timestamp(),
    active_version = NULL,
    updated_at = clock_timestamp()
WHERE id = $1 AND workspace_id = $2 AND deleted_at IS NULL;
