-- migrate:up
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

-- migrate:down
DROP TABLE IF EXISTS workspace_memory;
DROP TABLE IF EXISTS session_memory;
ALTER TABLE user_entitlements DROP CONSTRAINT IF EXISTS current_call_owner;
DROP TABLE IF EXISTS sessions;
