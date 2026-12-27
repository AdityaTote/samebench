-- name: GetUserByEmail :one
SELECT id, email, password_hash, status, deleted_at
FROM users
WHERE lower(btrim(email)) = lower(btrim($1));

-- name: GetUserByID :one
SELECT id, email, password_hash, status, deleted_at
FROM users
WHERE id = $1;

-- name: CreateUser :one
INSERT INTO users (email, password_hash, status)
VALUES (lower(btrim(sqlc.arg(email))), sqlc.narg(password_hash), 'active')
RETURNING id, email, status;

-- name: CreateUserProfile :exec
INSERT INTO user_profiles (user_id, display_name)
VALUES ($1, $2)
ON CONFLICT (user_id) DO NOTHING;

-- name: EnsureTrialEntitlement :exec
INSERT INTO user_entitlements (user_id, plan_code, access_mode)
VALUES ($1, 'trial', 'free')
ON CONFLICT (user_id) DO NOTHING;

-- name: GetOnboardingIncomplete :one
SELECT (onboarding_completed_at IS NULL)::boolean AS onboarding
FROM user_profiles
WHERE user_id = $1;

-- name: GetAuthIdentityBySubject :one
SELECT i.user_id, u.email, u.status, u.deleted_at
FROM auth_identities i
JOIN users u ON u.id = i.user_id
WHERE i.provider = 'google' AND i.provider_subject = $1;

-- name: GetAuthIdentityByUserID :one
SELECT user_id, provider, provider_subject, linked_at
FROM auth_identities
WHERE user_id = $1 AND provider = 'google';

-- name: CreateAuthIdentity :exec
INSERT INTO auth_identities (user_id, provider, provider_subject)
VALUES ($1, 'google', $2);

-- name: CreateAuthSession :one
INSERT INTO auth_sessions (user_id, refresh_token_hash, expires_at)
VALUES ($1, $2, $3)
RETURNING id;

-- name: GetAuthSessionForUpdate :one
SELECT s.id, s.user_id, s.expires_at, s.revoked_at, u.status AS user_status, u.deleted_at AS user_deleted_at
FROM auth_sessions s
JOIN users u ON u.id = s.user_id
WHERE s.refresh_token_hash = $1
FOR UPDATE OF s;

-- name: IsAuthSessionActive :one
SELECT EXISTS (
  SELECT 1
  FROM auth_sessions s
  JOIN users u ON u.id = s.user_id
  WHERE s.id = $1
    AND s.user_id = $2
    AND s.revoked_at IS NULL
    AND s.expires_at > clock_timestamp()
    AND u.status = 'active'
    AND u.deleted_at IS NULL
);

-- name: RotateAuthSession :exec
UPDATE auth_sessions
SET refresh_token_hash = $2,
    expires_at = $3
WHERE id = $1 AND revoked_at IS NULL;

-- name: RevokeAuthSessionByHash :exec
UPDATE auth_sessions
SET revoked_at = clock_timestamp()
WHERE refresh_token_hash = $1 AND revoked_at IS NULL;

-- name: CreateOAuthTransaction :exec
INSERT INTO oauth_transactions (purpose, state_hash, cookie_hash, nonce, pkce_verifier, user_id, auth_session_id, expires_at)
VALUES ($1, $2, $3, $4, $5, $6, $7, $8);

-- name: ConsumeOAuthTransaction :one
UPDATE oauth_transactions
SET consumed_at = clock_timestamp()
WHERE purpose = $1
  AND state_hash = $2
  AND cookie_hash = $3
  AND consumed_at IS NULL
  AND expires_at > clock_timestamp()
RETURNING id, purpose, nonce, pkce_verifier, user_id, auth_session_id;
