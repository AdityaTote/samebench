-- name: GetProfile :one
SELECT u.id AS user_id, u.email, p.display_name, p.avatar_key, p.preferred_language,
       p.preferences, (p.onboarding_completed_at IS NOT NULL)::boolean AS onboarding_completed, p.updated_at
FROM users u
JOIN user_profiles p ON p.user_id = u.id
WHERE u.id = $1 AND u.deleted_at IS NULL;

-- name: UpdateOnboarding :one
UPDATE user_profiles
SET display_name = $2,
    preferred_language = $3,
    preferences = $4,
    avatar_key = CASE WHEN $5::boolean THEN $6 ELSE avatar_key END,
    onboarding_completed_at = COALESCE(onboarding_completed_at, clock_timestamp()),
    updated_at = clock_timestamp()
WHERE user_id = $1
RETURNING user_id, display_name, avatar_key, preferred_language, preferences,
          (onboarding_completed_at IS NOT NULL)::boolean AS onboarding_completed, updated_at;

-- name: UpdateProfile :one
UPDATE user_profiles
SET display_name = CASE WHEN $2::boolean THEN $3 ELSE display_name END,
    preferred_language = CASE WHEN $4::boolean THEN $5 ELSE preferred_language END,
    preferences = CASE WHEN $6::boolean THEN $7 ELSE preferences END,
    avatar_key = CASE WHEN $8::boolean THEN $9 ELSE avatar_key END,
    updated_at = clock_timestamp()
WHERE user_id = $1
RETURNING user_id, display_name, avatar_key, preferred_language, preferences,
          (onboarding_completed_at IS NOT NULL)::boolean AS onboarding_completed, updated_at;

-- name: ResetProfile :exec
UPDATE user_profiles
SET display_name = NULL,
    avatar_key = NULL,
    preferred_language = NULL,
    preferences = '{}'::jsonb,
    onboarding_completed_at = NULL,
    updated_at = clock_timestamp()
WHERE user_id = $1;
