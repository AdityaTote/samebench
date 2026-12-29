-- migrate:up
-- Preserve the fraction across Tutor lease changes. Desk still bills whole seconds.
ALTER TABLE sessions ADD COLUMN duration_remainder_ms smallint NOT NULL DEFAULT 0
  CHECK (duration_remainder_ms BETWEEN 0 AND 999);

-- migrate:down
ALTER TABLE sessions DROP COLUMN duration_remainder_ms;
