-- name: CreateWorkspace :one
INSERT INTO workspaces (user_id, title, learning_objective, custom_instructions)
VALUES ($1, $2, $3, $4)
RETURNING id, title, learning_objective, custom_instructions, created_at, updated_at;

-- name: GetWorkspace :one
SELECT id, title, learning_objective, custom_instructions, created_at, updated_at
FROM workspaces
WHERE id = $1 AND user_id = $2 AND deleted_at IS NULL;

-- name: GetWorkspaceForUpdate :one
SELECT id, deleted_at
FROM workspaces
WHERE id = $1 AND user_id = $2 AND deleted_at IS NULL
FOR UPDATE;

-- name: ListWorkspacesFirst :many
SELECT id, title, learning_objective, custom_instructions, created_at, updated_at
FROM workspaces
WHERE user_id = $1 AND deleted_at IS NULL
ORDER BY updated_at DESC, id DESC
LIMIT $2;

-- name: ListWorkspacesAfter :many
SELECT id, title, learning_objective, custom_instructions, created_at, updated_at
FROM workspaces
WHERE user_id = $1 AND deleted_at IS NULL
  AND (updated_at, id) < (sqlc.arg(updated_at)::timestamptz, sqlc.arg(id)::uuid)
ORDER BY updated_at DESC, id DESC
LIMIT sqlc.arg(page_limit);

-- name: UpdateWorkspace :one
UPDATE workspaces
SET title = CASE WHEN $3::boolean THEN $4 ELSE title END,
    learning_objective = CASE WHEN $5::boolean THEN $6 ELSE learning_objective END,
    custom_instructions = CASE WHEN $7::boolean THEN $8 ELSE custom_instructions END,
    updated_at = clock_timestamp()
WHERE id = $1 AND user_id = $2 AND deleted_at IS NULL
RETURNING id, title, learning_objective, custom_instructions, created_at, updated_at;

-- name: HasOpenSessionInWorkspace :one
SELECT EXISTS (
  SELECT 1
  FROM sessions
  WHERE workspace_id = $1
    AND user_id = $2
    AND status IN ('connecting', 'active', 'reconnecting')
);

-- name: CancelWorkspaceIngestionJobs :exec
UPDATE ingestion_jobs
SET status = 'cancelled',
    lease_owner = NULL,
    lease_until = NULL,
    next_attempt_at = NULL,
    updated_at = clock_timestamp()
WHERE workspace_id = $1
  AND status IN ('queued', 'running', 'retry_wait');

-- name: CancelWorkspaceSourceVersions :exec
UPDATE source_versions
SET status = 'cancelled'
WHERE workspace_id = $1
  AND status IN ('pending_upload', 'queued', 'processing');

-- name: SoftDeleteWorkspaceSources :exec
UPDATE sources
SET deleted_at = clock_timestamp(),
    active_version = NULL,
    updated_at = clock_timestamp()
WHERE workspace_id = $1 AND deleted_at IS NULL;

-- name: SoftDeleteWorkspace :exec
UPDATE workspaces
SET deleted_at = clock_timestamp(),
    updated_at = clock_timestamp()
WHERE id = $1 AND user_id = $2 AND deleted_at IS NULL;
