-- name: GetAdmissionFacts :one
SELECT
  w.id AS workspace_id,
  u.status AS user_status,
  e.user_id AS entitlement_user_id,
  p.voice_limit_seconds,
  e.voice_used_seconds,
  e.active_session_id,
  e.expires_at AS entitlement_expires_at,
  EXISTS (
    SELECT 1 FROM source_catalog sc
    WHERE sc.workspace_id = w.id AND sc.is_searchable = true
  ) AS has_ready_source,
  clock_timestamp()::timestamptz AS db_now
FROM workspaces w
JOIN users u ON u.id = w.user_id AND u.deleted_at IS NULL
LEFT JOIN user_entitlements e ON e.user_id = u.id
LEFT JOIN plans p ON p.code = e.plan_code
WHERE w.id = $1 AND w.user_id = $2 AND w.deleted_at IS NULL;

-- name: InsertCreatedSession :one
INSERT INTO sessions (user_id, workspace_id, initial_instruction)
VALUES ($1, $2, $3)
RETURNING id, workspace_id, status;

-- name: PromoteSessionToConnecting :one
UPDATE sessions
SET status = 'connecting',
    setup_expires_at = clock_timestamp() + ($3 * interval '1 second'),
    grant_id = $4,
    grant_expires_at = clock_timestamp() + ($5 * interval '1 second'),
    updated_at = clock_timestamp()
WHERE id = $1 AND user_id = $2 AND status = 'created'
RETURNING id, workspace_id, status, budget_seconds, grant_id, grant_expires_at, setup_expires_at;

-- name: FailUnconsumedGrantOnSignError :exec
UPDATE sessions
SET status = 'failed',
    ended_at = clock_timestamp(),
    end_reason = 'grant_signing_failed',
    grant_id = NULL,
    grant_expires_at = NULL,
    updated_at = clock_timestamp()
WHERE id = $1
  AND user_id = $2
  AND status = 'connecting'
  AND grant_id = $3
  AND grant_consumed_at IS NULL
  AND (lease_until IS NULL OR lease_until <= clock_timestamp());

-- name: GetOwnedSessionForUpdate :one
SELECT s.id, s.user_id, s.workspace_id, s.status, s.budget_seconds,
       s.setup_expires_at, s.reconnect_until,
       s.grant_id, s.grant_expires_at, s.grant_consumed_at,
       s.lease_owner, s.lease_until,
       e.active_session_id,
       clock_timestamp()::timestamptz AS db_now
FROM sessions s
JOIN workspaces w ON w.id = s.workspace_id AND w.deleted_at IS NULL
LEFT JOIN user_entitlements e ON e.user_id = s.user_id
WHERE s.id = $1 AND s.user_id = $2
FOR UPDATE OF s;

-- name: ReplaceSessionGrant :one
UPDATE sessions
SET grant_id = $3,
    grant_expires_at = $4,
    grant_consumed_at = NULL,
    updated_at = clock_timestamp()
WHERE id = $1 AND user_id = $2
RETURNING id, workspace_id, status, budget_seconds, grant_id, grant_expires_at;

-- name: GetSession :one
SELECT s.id, s.workspace_id, s.title, s.status, s.created_at, s.started_at,
       s.ended_at, s.reconnect_until, s.duration_seconds, s.budget_seconds, s.end_reason
FROM sessions s
JOIN workspaces w ON w.id = s.workspace_id AND w.deleted_at IS NULL
WHERE s.id = $1 AND s.user_id = $2;

-- name: CheckOwnedWorkspace :one
SELECT id
FROM workspaces
WHERE id = $1 AND user_id = $2 AND deleted_at IS NULL;

-- name: ListWorkspaceSessionsFirst :many
SELECT s.id, s.workspace_id, s.title, s.status, s.created_at, s.started_at,
       s.ended_at, s.reconnect_until, s.duration_seconds, s.budget_seconds, s.end_reason
FROM sessions s
JOIN workspaces w ON w.id = s.workspace_id AND w.deleted_at IS NULL
WHERE s.workspace_id = $1 AND s.user_id = $2
ORDER BY s.created_at DESC, s.id DESC
LIMIT $3;

-- name: ListWorkspaceSessionsAfter :many
SELECT s.id, s.workspace_id, s.title, s.status, s.created_at, s.started_at,
       s.ended_at, s.reconnect_until, s.duration_seconds, s.budget_seconds, s.end_reason
FROM sessions s
JOIN workspaces w ON w.id = s.workspace_id AND w.deleted_at IS NULL
WHERE s.workspace_id = $1 AND s.user_id = $2
  AND (s.created_at, s.id) < (sqlc.arg(created_at)::timestamptz, sqlc.arg(id)::uuid)
ORDER BY s.created_at DESC, s.id DESC
LIMIT sqlc.arg(page_limit);
