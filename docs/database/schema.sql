-- Samebench | PostgreSQL + pgvector | V1 baseline | empty database
-- Provision pgvector and use UTF-8. Retrieval profile multilingual-e5-base:768:search:v1.
-- Index and Tutor share the local multilingual E5 Base encoder.
-- Application queries must resolve the authenticated owner and workspace.
-- Database grants and service roles are deployment-specific and intentionally omitted.
BEGIN;
CREATE EXTENSION IF NOT EXISTS vector;

-- 01 / Desk. No email sending in V1. Never auto-link by matching email.
CREATE TABLE users (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  email text NOT NULL CHECK (btrim(email) <> ''),
  password_hash text,
  status text NOT NULL DEFAULT 'active' CHECK (status IN ('active','suspended','invited')),
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  deleted_at timestamptz
);
CREATE UNIQUE INDEX users_email ON users (lower(btrim(email)));

-- One optional Google login per user. Provider subject comes from a verified ID token.
CREATE TABLE auth_identities (
  user_id uuid PRIMARY KEY REFERENCES users(id),
  provider text NOT NULL DEFAULT 'google' CHECK (provider='google'),
  provider_subject text NOT NULL CHECK (btrim(provider_subject) <> ''),
  linked_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (provider,provider_subject)
);

-- One row per Samebench device login. Store a digest of a random refresh token.
CREATE TABLE auth_sessions (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id uuid NOT NULL REFERENCES users(id),
  refresh_token_hash text UNIQUE NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  expires_at timestamptz NOT NULL,
  revoked_at timestamptz,
  CHECK (expires_at > created_at)
);
CREATE INDEX auth_sessions_user ON auth_sessions(user_id) WHERE revoked_at IS NULL;

-- One short-lived Google OAuth login or explicit account-linking transaction.
-- Consume atomically with consumed_at IS NULL AND expires_at > now().
CREATE TABLE oauth_transactions (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  purpose text NOT NULL CHECK (purpose IN ('signin','link')),
  state_hash text UNIQUE NOT NULL,
  cookie_hash text UNIQUE NOT NULL,
  nonce text NOT NULL CHECK (btrim(nonce) <> ''),
  pkce_verifier text NOT NULL CHECK (btrim(pkce_verifier) <> ''),
  user_id uuid REFERENCES users(id),
  auth_session_id uuid REFERENCES auth_sessions(id),
  created_at timestamptz NOT NULL DEFAULT now(),
  expires_at timestamptz NOT NULL,
  consumed_at timestamptz,
  CHECK (expires_at > created_at),
  CHECK ((purpose = 'signin' AND user_id IS NULL AND auth_session_id IS NULL)
      OR (purpose = 'link' AND user_id IS NOT NULL AND auth_session_id IS NOT NULL))
);
CREATE INDEX oauth_transactions_expiry ON oauth_transactions(expires_at) WHERE consumed_at IS NULL;

CREATE TABLE idempotency_keys (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id uuid NOT NULL REFERENCES users(id),
  idempotency_key uuid NOT NULL,
  method text NOT NULL,
  path text NOT NULL,
  request_hash text NOT NULL,
  resource_refs jsonb NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  expires_at timestamptz NOT NULL,
  UNIQUE (user_id,method,path,idempotency_key),
  CHECK (jsonb_typeof(resource_refs)='object'),
  CHECK (expires_at > created_at)
);
CREATE INDEX idempotency_expiry ON idempotency_keys(expires_at);

-- Explicit preferences win over learned notes. Change memory with a revision check.
CREATE TABLE user_profiles (
  user_id uuid PRIMARY KEY REFERENCES users(id),
  display_name text,
  avatar_key text,
  preferred_language text,
  onboarding_completed_at timestamptz,
  preferences jsonb NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(preferences)='object'),
  memory_md text NOT NULL DEFAULT '',
  memory_revision bigint NOT NULL DEFAULT 0 CHECK (memory_revision >= 0),
  updated_at timestamptz NOT NULL DEFAULT now()
);

-- V1 plans specify a lifetime allowance of connected voice time per user.
-- Plan codes are stable. Create a new plan code for changed terms.
CREATE TABLE plans (
  code text PRIMARY KEY,
  name text NOT NULL,
  voice_limit_seconds integer NOT NULL CHECK (voice_limit_seconds >= 0),
  limits jsonb NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(limits)='object')
);
INSERT INTO plans (code,name,voice_limit_seconds) VALUES ('trial','Trial',1200);

-- One assignment per account. Preserve the row when access is extended.
-- Signup or invitation acceptance creates the row. Sign-ins never reset usage.
CREATE TABLE user_entitlements (
  user_id uuid PRIMARY KEY REFERENCES users(id),
  plan_code text NOT NULL DEFAULT 'trial' REFERENCES plans(code),
  access_mode text NOT NULL CHECK (access_mode IN ('free','invite')),
  voice_used_seconds integer NOT NULL DEFAULT 0 CHECK (voice_used_seconds >= 0),
  active_session_id uuid,
  granted_at timestamptz NOT NULL DEFAULT now(),
  expires_at timestamptz,
  CHECK (expires_at IS NULL OR expires_at > granted_at)
);
CREATE INDEX entitlement_plan ON user_entitlements(plan_code);

CREATE TABLE workspaces (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id uuid NOT NULL REFERENCES users(id),
  title text NOT NULL,
  learning_objective text,
  custom_instructions text,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  deleted_at timestamptz,
  UNIQUE (user_id,id)
);
CREATE INDEX workspaces_owner ON workspaces(user_id,updated_at DESC) WHERE deleted_at IS NULL;

-- 02 / Call history. Explicit hangup or expiry of reconnect grace seals the call.
CREATE TABLE sessions (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id uuid NOT NULL,
  workspace_id uuid NOT NULL,
  title text,
  initial_instruction text,
  title_edited_at timestamptz,
  setup_expires_at timestamptz,
  grant_id uuid,
  grant_expires_at timestamptz,
  grant_consumed_at timestamptz,
  lease_owner text,
  lease_generation bigint NOT NULL DEFAULT 0,
  lease_until timestamptz,
  status text NOT NULL DEFAULT 'created' CHECK (status IN
    ('created','connecting','active','reconnecting','ended','failed')),
  started_at timestamptz,
  reconnect_until timestamptz,
  ended_at timestamptz,
  end_reason text,
  duration_seconds integer NOT NULL DEFAULT 0 CHECK (duration_seconds >= 0),
  duration_remainder_ms smallint NOT NULL DEFAULT 0 CHECK (duration_remainder_ms BETWEEN 0 AND 999),
  budget_seconds integer CHECK (budget_seconds > 0),
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  FOREIGN KEY (user_id,workspace_id) REFERENCES workspaces(user_id,id),
  UNIQUE (user_id,id),
  UNIQUE (workspace_id,id),
  CHECK (status NOT IN ('created','connecting') OR duration_seconds=0),
  CHECK (budget_seconds IS NOT NULL OR duration_seconds=0),
  CHECK (duration_seconds <= budget_seconds),
  CHECK (ended_at IS NULL OR started_at IS NULL OR ended_at >= started_at),
  CHECK (status <> 'ended' OR (ended_at IS NOT NULL AND duration_seconds IS NOT NULL)),
  CHECK (status <> 'reconnecting' OR reconnect_until IS NOT NULL),
  CHECK (lease_generation >= 0),
  CHECK ((lease_owner IS NULL) = (lease_until IS NULL)),
  CHECK ((grant_id IS NULL) = (grant_expires_at IS NULL)),
  CHECK (grant_consumed_at IS NULL OR (grant_id IS NOT NULL AND grant_consumed_at < grant_expires_at)),
  CHECK (status <> 'connecting' OR setup_expires_at IS NOT NULL)
);
CREATE INDEX sessions_setup_due ON sessions(setup_expires_at) WHERE status='connecting';
CREATE INDEX sessions_lease_due ON sessions(lease_until) WHERE lease_owner IS NOT NULL;
CREATE INDEX sessions_reconnect_due ON sessions(reconnect_until) WHERE status='reconnecting';
CREATE INDEX sessions_history ON sessions(workspace_id,created_at DESC);

ALTER TABLE user_entitlements ADD CONSTRAINT current_call_owner
  FOREIGN KEY (user_id,active_session_id) REFERENCES sessions(user_id,id);

-- A compact snapshot. Restore it, then replay committed turns above through_seq.
CREATE TABLE session_memory (
  session_id uuid PRIMARY KEY REFERENCES sessions(id),
  through_seq bigint NOT NULL DEFAULT 0 CHECK (through_seq >= 0),
  state_md text NOT NULL DEFAULT '',
  revision bigint NOT NULL DEFAULT 0 CHECK (revision >= 0),
  updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE workspace_memory (
  workspace_id uuid PRIMARY KEY REFERENCES workspaces(id),
  notes_md text NOT NULL DEFAULT '',
  learning_state_md text NOT NULL DEFAULT '',
  revision bigint NOT NULL DEFAULT 0 CHECK (revision >= 0),
  updated_at timestamptz NOT NULL DEFAULT now()
);

-- 03 / Index. A source is a stable catalog entry. Versions pin actual inputs.
-- In one transaction insert the source, insert v1, then commit (deferred target FK).
CREATE TABLE sources (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id uuid NOT NULL REFERENCES workspaces(id),
  title text NOT NULL,
  metadata jsonb NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(metadata)='object'),
  target_version integer NOT NULL DEFAULT 1 CHECK (target_version > 0),
  active_version integer,
  deleted_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (workspace_id,id),
  CHECK (active_version IS NULL OR active_version BETWEEN 1 AND target_version),
  CHECK (deleted_at IS NULL OR active_version IS NULL)
);
CREATE INDEX sources_catalog ON sources(workspace_id,created_at DESC) WHERE deleted_at IS NULL;

-- Use UTF-8 storage. Larger pastes use private objects. URL inputs may also
-- acquire a pinned snapshot. Never put a temporary signed URL in object_key.
CREATE TABLE source_versions (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id uuid NOT NULL,
  source_id uuid NOT NULL,
  version integer NOT NULL CHECK (version > 0),
  input_kind text NOT NULL CHECK (input_kind IN ('upload','url','paste')),
  original_url text,
  original_filename text,
  inline_text text,
  object_key text,
  object_version text,
  content_type text CHECK (content_type IN ('document','website','youtube','image','audio','video','text')),
  mime_type text,
  extension text,
  size_bytes bigint CHECK (size_bytes >= 0),
  content_hash text,
  metadata jsonb NOT NULL DEFAULT '{}',
  status text NOT NULL CHECK (status IN ('pending_upload','queued','processing','ready','failed','cancelled','retired')),
  snapshot_ref text,
  manifest_ref text,
  coverage jsonb NOT NULL DEFAULT '{}',
  embedding_profile text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  ready_at timestamptz,
  FOREIGN KEY (workspace_id,source_id) REFERENCES sources(workspace_id,id),
  UNIQUE (workspace_id,source_id,version),
  UNIQUE (workspace_id,id),
  CHECK (CASE input_kind
    WHEN 'url' THEN nullif(btrim(original_url),'') IS NOT NULL AND inline_text IS NULL
    WHEN 'upload' THEN original_url IS NULL AND inline_text IS NULL AND nullif(btrim(object_key),'') IS NOT NULL
    WHEN 'paste' THEN original_url IS NULL AND ((inline_text IS NOT NULL AND object_key IS NULL)
      OR (inline_text IS NULL AND nullif(btrim(object_key),'') IS NOT NULL))
    ELSE false END),
  CHECK (status <> 'ready' OR ready_at IS NOT NULL),
  CHECK (inline_text IS NULL OR (inline_text ~ '[^[:space:]]' AND octet_length(inline_text) <= 8192))
);
ALTER TABLE sources ADD CONSTRAINT target_version_fk
  FOREIGN KEY (workspace_id,id,target_version)
  REFERENCES source_versions(workspace_id,source_id,version) DEFERRABLE INITIALLY DEFERRED;
ALTER TABLE sources ADD CONSTRAINT active_version_fk
  FOREIGN KEY (workspace_id,id,active_version)
  REFERENCES source_versions(workspace_id,source_id,version);

CREATE TABLE ingestion_jobs (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id uuid NOT NULL,
  source_version_id uuid NOT NULL UNIQUE,
  stage text NOT NULL DEFAULT 'acquisition' CHECK (stage IN
    ('acquisition','extraction','normalization','cleaning','chunking','enrichment','embedding','indexing','validation','publication')),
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
  FOREIGN KEY (workspace_id,source_version_id) REFERENCES source_versions(workspace_id,id),
  CHECK (attempt BETWEEN 1 AND max_attempts),
  CHECK (status <> 'retry_wait' OR next_attempt_at IS NOT NULL),
  CHECK (status <> 'running' OR (lease_owner IS NOT NULL AND lease_until IS NOT NULL)),
  CHECK (replay_count >= 0),
  CHECK (status <> 'failed' OR (failed_at IS NOT NULL AND error_code IS NOT NULL AND error_message IS NOT NULL AND last_event_id IS NOT NULL))
);
CREATE INDEX ingestion_due ON ingestion_jobs(next_attempt_at) WHERE status='retry_wait';
CREATE INDEX ingestion_expiry ON ingestion_jobs(lease_until) WHERE status='running';
CREATE INDEX ingestion_scope ON ingestion_jobs(workspace_id,created_at DESC);

CREATE TABLE ingestion_checkpoints (
  job_id uuid NOT NULL REFERENCES ingestion_jobs(id),
  stage text NOT NULL,
  manifest_id text NOT NULL,
  batch_id text NOT NULL,
  artifact_key text,
  fingerprint text NOT NULL,
  accepted_ids jsonb NOT NULL DEFAULT '[]' CHECK (jsonb_typeof(accepted_ids)='array'),
  completed_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (job_id,stage,manifest_id,batch_id)
);

-- Write only validated vectors. The manifest fixes IDs and ordinal ordering.
CREATE TABLE chunks (
  id uuid PRIMARY KEY,
  workspace_id uuid NOT NULL,
  source_version_id uuid NOT NULL,
  ordinal integer NOT NULL CHECK (ordinal > 0),
  content text NOT NULL CHECK (btrim(content) <> ''),
  search_text text NOT NULL,
  token_count integer CHECK (token_count >= 0),
  locations jsonb NOT NULL CHECK (jsonb_typeof(locations)='array' AND jsonb_array_length(locations)>0),
  metadata jsonb NOT NULL DEFAULT '{}',
  input_fingerprint text NOT NULL,
  embedding vector(768) NOT NULL,
  search_vector tsvector GENERATED ALWAYS AS (to_tsvector('simple'::regconfig,search_text)) STORED,
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (source_version_id,ordinal),
  FOREIGN KEY (workspace_id,source_version_id) REFERENCES source_versions(workspace_id,id)
);
CREATE INDEX chunks_scope ON chunks(workspace_id,source_version_id);
CREATE INDEX chunks_terms ON chunks USING gin(search_vector);

-- Target status answers "how is the latest upload going?". Active state answers
-- "can I retrieve anything now?". The publisher validates all batches first.
CREATE VIEW source_catalog AS
SELECT s.workspace_id,s.id AS source_id,s.title,s.metadata,s.target_version,s.active_version,
       t.status AS target_status,t.input_kind,t.content_type,t.original_url,t.original_filename,
       j.stage,j.status AS job_status,j.error_code,
       (a.id IS NOT NULL) AS is_searchable,
       (a.id IS NOT NULL AND a.version=t.version) AS latest_is_searchable
FROM sources s
JOIN workspaces w ON w.id=s.workspace_id AND w.deleted_at IS NULL
JOIN source_versions t ON (t.workspace_id,t.source_id,t.version)=(s.workspace_id,s.id,s.target_version)
LEFT JOIN source_versions a ON (a.workspace_id,a.source_id,a.version)=(s.workspace_id,s.id,s.active_version)
  AND a.status='ready'
LEFT JOIN ingestion_jobs j ON j.source_version_id=t.id
WHERE s.deleted_at IS NULL;

-- The authenticated workspace and matching profile are still required at query time.
CREATE VIEW visible_chunks AS
SELECT c.*,v.source_id,v.version,v.embedding_profile,s.title
FROM chunks c
JOIN source_versions v ON v.id=c.source_version_id AND v.workspace_id=c.workspace_id
JOIN sources s ON s.id=v.source_id AND s.workspace_id=v.workspace_id AND s.active_version=v.version
JOIN workspaces w ON w.id=s.workspace_id
WHERE v.status='ready' AND s.deleted_at IS NULL AND w.deleted_at IS NULL;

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

CREATE TABLE worker_failures (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  worker text NOT NULL,
  queue_name text NOT NULL,
  failure_key text NOT NULL,
  event_id uuid,
  correlation_id uuid,
  error_code text NOT NULL,
  error_message text NOT NULL,
  attempts integer NOT NULL DEFAULT 1,
  first_failed_at timestamptz NOT NULL DEFAULT now(),
  last_failed_at timestamptz NOT NULL DEFAULT now(),
  resolved_at timestamptz,
  UNIQUE (worker,queue_name,failure_key),
  CHECK (worker IN ('index','recall')),
  CHECK (attempts > 0),
  CHECK (last_failed_at >= first_failed_at)
);
CREATE INDEX worker_failures_open ON worker_failures(last_failed_at) WHERE resolved_at IS NULL;

-- 05 / Meter real usage from the component that observes it.
-- A stable event key deduplicates repeated delivery of the same measurement.
-- Billable provider retries are distinct measurements.
CREATE TABLE usage_events (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id uuid NOT NULL REFERENCES users(id),
  workspace_id uuid,
  session_id uuid,
  source_version_id uuid,
  deduplication_key text NOT NULL UNIQUE,
  usage_type text NOT NULL,
  provider text,
  model text,
  quantity numeric(24,6) NOT NULL CHECK (quantity >= 0),
  unit text NOT NULL,
  CHECK (usage_type <> 'voice_duration' OR session_id IS NOT NULL),
  CHECK ((usage_type,unit) IN (
    ('voice_duration','seconds'),('stt_audio','seconds'),('tts_audio','seconds'),
    ('tts_text','characters'),('llm_input','tokens'),('llm_output','tokens'),
    ('embedding_input','tokens'),('ocr','pages'),('storage','bytes')
  )),
  occurred_at timestamptz NOT NULL DEFAULT now(),
  FOREIGN KEY (user_id,workspace_id) REFERENCES workspaces(user_id,id),
  FOREIGN KEY (workspace_id,session_id) REFERENCES sessions(workspace_id,id),
  FOREIGN KEY (workspace_id,source_version_id) REFERENCES source_versions(workspace_id,id),
  CHECK ((session_id IS NULL AND source_version_id IS NULL) OR workspace_id IS NOT NULL)
);
CREATE UNIQUE INDEX usage_voice_duration_once ON usage_events(session_id) WHERE usage_type='voice_duration';

CREATE INDEX usage_user_time ON usage_events(user_id,occurred_at DESC);
CREATE INDEX usage_session ON usage_events(session_id) WHERE session_id IS NOT NULL;

-- 06 / Plan enforcement. Only the trusted backend may assign plans and
-- record connected time. Never reset voice_used_seconds on login or reconnect.
-- Admission reads the plan and atomically sets the account's active session.
-- Retain the assignment and its usage when workspace history is deleted.
-- Plan changes must wait until the call is closed. Expiry gates new calls.
-- Insert a 'created' session. Set setup_expires_at and grant fields when
-- moving to 'connecting' to obtain
-- the remaining plan allowance and RETURNING budget_seconds. Tutor
-- must stop at that connected-time budget and checkpoint elapsed seconds.
-- Reconnecting retains the claim. Recover abandoned calls by ending the same
-- session at its last confirmed duration after grace. Never delete a live call.
-- On end, seal turns, insert voice_duration and enqueue completion in
-- the SAME transaction as the status update. Use the old status as a guard.
CREATE FUNCTION enforce_call_plan() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
  remaining integer;
BEGIN
  IF TG_OP='INSERT' THEN
    IF NEW.status <> 'created' OR NEW.duration_seconds <> 0 OR NEW.budget_seconds IS NOT NULL THEN
      RAISE EXCEPTION 'Create an unstarted call first';
    END IF;
    RETURN NEW;
  END IF;
  IF NEW.id <> OLD.id OR NEW.user_id <> OLD.user_id OR NEW.workspace_id <> OLD.workspace_id
     OR NEW.budget_seconds IS DISTINCT FROM OLD.budget_seconds THEN
    RAISE EXCEPTION 'Call owner, identifiers and issued budget are fixed';
  END IF;
  IF NEW.duration_seconds < OLD.duration_seconds THEN
    RAISE EXCEPTION 'Connected time cannot decrease';
  END IF;
  IF OLD.status IN ('ended','failed') THEN
    IF NEW.status <> OLD.status OR NEW.duration_seconds <> OLD.duration_seconds THEN
      RAISE EXCEPTION 'Finalized call time and status are fixed';
    END IF;
    RETURN NEW;
  END IF;
  IF OLD.status=NEW.status THEN
    RETURN NEW;
  END IF;
  IF OLD.status='created' AND NEW.status='connecting' THEN
    UPDATE user_entitlements AS e SET active_session_id=NEW.id
    FROM plans AS p, users AS u, workspaces AS w
    WHERE e.user_id=NEW.user_id AND e.plan_code=p.code AND e.active_session_id IS NULL
      AND e.voice_used_seconds < p.voice_limit_seconds
      AND e.granted_at <= clock_timestamp()
      AND (e.expires_at IS NULL OR e.expires_at > clock_timestamp())
      AND u.id=e.user_id AND u.status='active' AND u.deleted_at IS NULL
      AND w.id=NEW.workspace_id AND w.user_id=e.user_id AND w.deleted_at IS NULL
    RETURNING p.voice_limit_seconds-e.voice_used_seconds INTO remaining;
    IF NOT FOUND THEN
      RAISE EXCEPTION 'Call unavailable: check access, remaining plan time and active calls';
    END IF;
    NEW.budget_seconds := remaining;
  ELSIF OLD.status='created' AND NEW.status='failed' AND NEW.duration_seconds=0 THEN
    RETURN NEW;
  ELSIF NEW.status IN ('ended','failed') AND OLD.status IN ('connecting','active','reconnecting') THEN
    IF OLD.status='connecting' AND NEW.duration_seconds <> 0 THEN
      RAISE EXCEPTION 'Connection setup is free';
    END IF;
    UPDATE user_entitlements AS e
       SET active_session_id=NULL, voice_used_seconds=e.voice_used_seconds+NEW.duration_seconds
      FROM plans AS p
     WHERE e.user_id=NEW.user_id AND e.active_session_id=NEW.id
       AND e.plan_code=p.code AND NEW.duration_seconds <= p.voice_limit_seconds-e.voice_used_seconds;
    IF NOT FOUND THEN
      RAISE EXCEPTION 'Call is not current or recorded time exceeds the plan allowance';
    END IF;
  ELSIF (OLD.status='connecting' AND NEW.status='active')
     OR (OLD.status='active' AND NEW.status='reconnecting')
     OR (OLD.status='reconnecting' AND NEW.status='active') THEN
    RETURN NEW;
  ELSE
    RAISE EXCEPTION 'Invalid call transition from % to %', OLD.status, NEW.status;
  END IF;
  RETURN NEW;
END;
$$;
CREATE TRIGGER call_plan BEFORE INSERT OR UPDATE ON sessions
FOR EACH ROW EXECUTE FUNCTION enforce_call_plan();

-- Polymorphic event envelope. aggregate_id is a reference in the event contract,
-- not a foreign key. No credentials, signed URLs, raw text or transcripts.
CREATE TABLE outbox_events (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  event_type text NOT NULL,
  aggregate_id uuid NOT NULL,
  correlation_id uuid NOT NULL,
  deduplication_key text NOT NULL UNIQUE,
  exchange_name text NOT NULL,
  routing_key text NOT NULL,
  payload jsonb NOT NULL CHECK (jsonb_typeof(payload)='object'),
  available_at timestamptz NOT NULL DEFAULT now(),
  dispatch_attempts integer NOT NULL DEFAULT 0 CHECK (dispatch_attempts >= 0),
  lease_owner text,
  lease_generation bigint NOT NULL DEFAULT 0,
  lease_until timestamptz,
  published_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(),
  CHECK (lease_generation >= 0)
);
CREATE INDEX outbox_correlation ON outbox_events(correlation_id);
CREATE INDEX outbox_due ON outbox_events(available_at,id) WHERE published_at IS NULL;
COMMIT;

-- New user flow: insert users, user_profiles and user_entitlements together.
-- INSERT INTO user_entitlements(user_id,access_mode) VALUES ($1,'free')
-- ON CONFLICT (user_id) DO NOTHING;
-- The plan limit covers all workspaces. During a call subtract its live
-- connected seconds as well. Only finalization increments voice_used_seconds.
-- SELECT p.name, p.voice_limit_seconds, e.voice_used_seconds,
--        greatest(0,p.voice_limit_seconds-e.voice_used_seconds-coalesce(s.duration_seconds,0))
--        AS remaining_seconds
-- FROM user_entitlements e JOIN plans p ON p.code=e.plan_code
-- LEFT JOIN sessions s ON s.id=e.active_session_id WHERE e.user_id=$1;
-- Recover active state from session_memory and transcript_turns.
-- The archive_transcript post-call job uploads JSON to S3 and records metadata
-- after verification. Provider metering in usage_events never affects plan time.
-- Usage examples (parameterized by the service)
-- SELECT * FROM source_catalog WHERE workspace_id=$1;
-- SELECT id,content,title,locations,embedding <=> $3::vector AS distance
-- FROM visible_chunks WHERE workspace_id=$1 AND embedding_profile=$2
-- ORDER BY embedding <=> $3::vector LIMIT 8;
-- SELECT * FROM visible_chunks WHERE workspace_id=$1 AND embedding_profile=$2
-- AND search_vector @@ plainto_tsquery('simple',$3);
--
-- Worker claims: use the expected attempt and scope from a validated event.
-- UPDATE ingestion_jobs SET status='running',lease_owner=$1,
--   lease_generation=lease_generation+1,lease_until=clock_timestamp()+interval '60 seconds',
--   started_at=coalesce(started_at,now()),updated_at=now(),next_attempt_at=NULL
-- WHERE id=$2 AND workspace_id=$3 AND attempt=$4 AND last_event_id=$5 AND status IN ('queued','retry_wait')
-- AND (next_attempt_at IS NULL OR next_attempt_at<=clock_timestamp())
-- RETURNING lease_generation;
-- Reconcile expired leases separately. In every batch transaction lock and check
-- the source, version and job in that order. Check target, deletion, generation,
-- owner, expiry and running state. Roll back on a failed guard. Stage chunks and
-- their checkpoint together. Keep long provider calls outside transactions.
-- In final publication, check the exact manifest against staged IDs, locations,
-- coverage, profile, vector validity and fingerprints. In one transaction retire
-- the previous version, mark the new version ready, switch active_version,
-- finish the job and insert source.ready in outbox_events. ACK after commit.
--
-- Update timestamps are application-maintained. Use revision guards on memory:
-- UPDATE workspace_memory SET learning_state_md=$1,revision=revision+1,updated_at=now()
-- WHERE workspace_id=$2 AND revision=$3 RETURNING revision;
-- On conflict reload the latest state, reconcile the evidence and reapply only
-- the validated patch. Commit job completion and memory changes together.
