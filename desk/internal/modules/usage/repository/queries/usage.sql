-- name: GetUsageSummary :one
SELECT e.plan_code, p.name AS plan_name, e.access_mode,
       p.voice_limit_seconds, e.voice_used_seconds,
       COALESCE(s.duration_seconds, 0)::integer AS active_duration_seconds,
       GREATEST(0, p.voice_limit_seconds - e.voice_used_seconds - COALESCE(s.duration_seconds, 0))::integer AS remaining_seconds,
       e.active_session_id,
       e.expires_at
FROM user_entitlements e
JOIN plans p ON p.code = e.plan_code
LEFT JOIN sessions s ON s.id = e.active_session_id AND s.user_id = e.user_id
WHERE e.user_id = $1;

-- name: CheckOwnedWorkspace :one
SELECT id
FROM workspaces
WHERE id = $1 AND user_id = $2 AND deleted_at IS NULL;

-- name: CheckOwnedSession :one
SELECT s.id, s.workspace_id
FROM sessions s
JOIN workspaces w ON w.id = s.workspace_id AND w.deleted_at IS NULL
WHERE s.id = $1 AND s.user_id = $2;

-- name: ListUsageEventsFirst :many
SELECT ue.id, ue.workspace_id, ue.session_id, ue.usage_type,
       ue.quantity::double precision AS quantity, ue.unit, ue.occurred_at
FROM usage_events ue
JOIN workspaces w ON w.id = ue.workspace_id AND w.deleted_at IS NULL
WHERE ue.user_id = $1
  AND ue.usage_type = 'voice_duration'
  AND (sqlc.narg(workspace_id)::uuid IS NULL OR ue.workspace_id = sqlc.narg(workspace_id)::uuid)
  AND (sqlc.narg(session_id)::uuid IS NULL OR ue.session_id = sqlc.narg(session_id)::uuid)
ORDER BY ue.occurred_at DESC, ue.id DESC
LIMIT $2;

-- name: ListUsageEventsAfter :many
SELECT ue.id, ue.workspace_id, ue.session_id, ue.usage_type,
       ue.quantity::double precision AS quantity, ue.unit, ue.occurred_at
FROM usage_events ue
JOIN workspaces w ON w.id = ue.workspace_id AND w.deleted_at IS NULL
WHERE ue.user_id = $1
  AND ue.usage_type = 'voice_duration'
  AND (sqlc.narg(workspace_id)::uuid IS NULL OR ue.workspace_id = sqlc.narg(workspace_id)::uuid)
  AND (sqlc.narg(session_id)::uuid IS NULL OR ue.session_id = sqlc.narg(session_id)::uuid)
  AND (ue.occurred_at, ue.id) < (sqlc.arg(occurred_at)::timestamptz, sqlc.arg(id)::uuid)
ORDER BY ue.occurred_at DESC, ue.id DESC
LIMIT sqlc.arg(page_limit);
