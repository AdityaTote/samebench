-- migrate:up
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

-- migrate:down
DROP TABLE IF EXISTS workspaces;
DROP TABLE IF EXISTS user_entitlements;
DROP TABLE IF EXISTS plans;
DROP TABLE IF EXISTS user_profiles;
DROP TABLE IF EXISTS idempotency_keys;
DROP TABLE IF EXISTS oauth_transactions;
DROP TABLE IF EXISTS auth_sessions;
DROP TABLE IF EXISTS auth_identities;
DROP TABLE IF EXISTS users;
