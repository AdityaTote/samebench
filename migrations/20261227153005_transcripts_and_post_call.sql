-- migrate:up
-- 04 / Tutor. Append finalized speech and checkpoint delivered segments.
-- Protect the finalization boundary by locking the session row before writes.
-- For an assistant turn, content is the confirmed played portion only.
CREATE TABLE transcript_turns (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  session_id uuid NOT NULL REFERENCES sessions(id),
  sequence_no bigint NOT NULL CHECK (sequence_no > 0),
  speaker text NOT NULL CHECK (speaker IN ('user','agent')),
  content text NOT NULL,
  start_ms bigint NOT NULL CHECK (start_ms >= 0),
  end_ms bigint CHECK (end_ms >= start_ms),
  interrupted boolean NOT NULL DEFAULT false,
  is_final boolean NOT NULL DEFAULT false,
  citations jsonb NOT NULL DEFAULT '[]' CHECK (jsonb_typeof(citations)='array'),
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (session_id,sequence_no)
);
-- Row created after a verified private S3 JSON export. Include turn IDs and
-- location snapshots in that JSON. Authorize referenced sources again on read.
CREATE TABLE transcripts (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  session_id uuid NOT NULL UNIQUE REFERENCES sessions(id),
  object_key text NOT NULL UNIQUE,
  object_version text,
  format_version integer NOT NULL DEFAULT 1 CHECK (format_version > 0),
  size_bytes bigint NOT NULL CHECK (size_bytes >= 0),
  checksum text NOT NULL,
  turn_count bigint NOT NULL CHECK (turn_count >= 0),
  archived_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE post_call_jobs (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  session_id uuid NOT NULL REFERENCES sessions(id),
  task_type text NOT NULL CHECK (task_type IN ('archive_transcript','conversation_synthesis','learning_analysis')),
  status text NOT NULL DEFAULT 'queued' CHECK (status IN ('queued','running','retry_wait','completed','failed','cancelled')),
  attempt integer NOT NULL DEFAULT 1,
  max_attempts integer NOT NULL DEFAULT 4,
  next_attempt_at timestamptz,
  lease_owner text,
  lease_generation bigint NOT NULL DEFAULT 0 CHECK (lease_generation >= 0),
  lease_until timestamptz,
  error_code text,
  error_message text,
  failed_at timestamptz,
  last_event_id uuid,
  replay_count integer NOT NULL DEFAULT 0,
  started_at timestamptz,
  completed_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (session_id,task_type),
  CHECK (attempt BETWEEN 1 AND max_attempts),
  CHECK (status <> 'retry_wait' OR next_attempt_at IS NOT NULL),
  CHECK (status <> 'running' OR (lease_owner IS NOT NULL AND lease_until IS NOT NULL)),
  CHECK (replay_count >= 0),
  CHECK (status <> 'failed' OR (failed_at IS NOT NULL AND error_code IS NOT NULL AND error_message IS NOT NULL AND last_event_id IS NOT NULL))
);
CREATE INDEX post_call_due ON post_call_jobs(next_attempt_at) WHERE status='retry_wait';
CREATE INDEX post_call_expiry ON post_call_jobs(lease_until) WHERE status='running';

CREATE TABLE session_artifacts (
  session_id uuid PRIMARY KEY REFERENCES sessions(id),
  description text,
  summary text NOT NULL,
  key_points jsonb NOT NULL DEFAULT '[]',
  detailed_notes_md text,
  unresolved_questions jsonb NOT NULL DEFAULT '[]',
  revision_topics jsonb NOT NULL DEFAULT '[]',
  next_topics jsonb NOT NULL DEFAULT '[]',
  source_references jsonb NOT NULL DEFAULT '[]',
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);

-- migrate:down
DROP TABLE IF EXISTS session_artifacts;
DROP TABLE IF EXISTS post_call_jobs;
DROP TABLE IF EXISTS transcripts;
DROP TABLE IF EXISTS transcript_turns;
