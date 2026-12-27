-- name: GetOwnedSession :one
SELECT s.id, s.workspace_id, s.status, s.title, s.created_at
FROM sessions s
JOIN workspaces w ON w.id = s.workspace_id AND w.deleted_at IS NULL
WHERE s.id = $1 AND s.user_id = $2;

-- name: CheckOwnedWorkspace :one
SELECT id
FROM workspaces
WHERE id = $1 AND user_id = $2 AND deleted_at IS NULL;

-- name: CountFinalTranscriptTurns :one
SELECT count(*)
FROM transcript_turns
WHERE session_id = $1 AND is_final = true;

-- name: GetTranscriptArchive :one
SELECT object_key, object_version, checksum, turn_count
FROM transcripts
WHERE session_id = $1;

-- name: ListPostCallJobs :many
SELECT task_type, status
FROM post_call_jobs
WHERE session_id = $1;

-- name: ListTranscriptTurns :many
SELECT sequence_no, speaker, content, start_ms, end_ms, interrupted, citations
FROM transcript_turns
WHERE session_id = $1
  AND is_final = true
  AND sequence_no > $2
ORDER BY sequence_no ASC
LIMIT $3;

-- name: GetSessionArtifact :one
SELECT s.id AS session_id, s.title, a.description, a.summary, a.key_points,
       a.detailed_notes_md, a.unresolved_questions, a.revision_topics,
       a.next_topics, a.source_references
FROM session_artifacts a
JOIN sessions s ON s.id = a.session_id
JOIN workspaces w ON w.id = s.workspace_id AND w.deleted_at IS NULL
WHERE a.session_id = $1 AND s.user_id = $2;

-- name: GetSynthesisJobStatus :one
SELECT status
FROM post_call_jobs
WHERE session_id = $1 AND task_type = 'conversation_synthesis';

-- name: ListWorkspaceArtifactsFirst :many
SELECT s.id AS session_id, s.title, s.created_at, a.description, a.summary, a.key_points,
       a.detailed_notes_md, a.unresolved_questions, a.revision_topics,
       a.next_topics, a.source_references
FROM session_artifacts a
JOIN sessions s ON s.id = a.session_id
JOIN workspaces w ON w.id = s.workspace_id AND w.deleted_at IS NULL
WHERE s.workspace_id = $1 AND s.user_id = $2
ORDER BY s.created_at DESC, s.id DESC
LIMIT $3;

-- name: ListWorkspaceArtifactsAfter :many
SELECT s.id AS session_id, s.title, s.created_at, a.description, a.summary, a.key_points,
       a.detailed_notes_md, a.unresolved_questions, a.revision_topics,
       a.next_topics, a.source_references
FROM session_artifacts a
JOIN sessions s ON s.id = a.session_id
JOIN workspaces w ON w.id = s.workspace_id AND w.deleted_at IS NULL
WHERE s.workspace_id = $1 AND s.user_id = $2
  AND (s.created_at, s.id) < (sqlc.arg(created_at)::timestamptz, sqlc.arg(id)::uuid)
ORDER BY s.created_at DESC, s.id DESC
LIMIT sqlc.arg(page_limit);
