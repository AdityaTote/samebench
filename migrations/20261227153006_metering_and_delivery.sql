-- migrate:up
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

-- migrate:down
DROP TABLE IF EXISTS outbox_events;
DROP TABLE IF EXISTS usage_events;
DROP TABLE IF EXISTS worker_failures;
