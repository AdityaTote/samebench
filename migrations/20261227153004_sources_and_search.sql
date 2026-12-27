-- migrate:up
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

-- migrate:down
DROP VIEW IF EXISTS visible_chunks;
DROP VIEW IF EXISTS source_catalog;
DROP TABLE IF EXISTS chunks;
DROP TABLE IF EXISTS ingestion_checkpoints;
DROP TABLE IF EXISTS ingestion_jobs;
ALTER TABLE sources DROP CONSTRAINT IF EXISTS active_version_fk;
ALTER TABLE sources DROP CONSTRAINT IF EXISTS target_version_fk;
DROP TABLE IF EXISTS source_versions;
DROP TABLE IF EXISTS sources;
