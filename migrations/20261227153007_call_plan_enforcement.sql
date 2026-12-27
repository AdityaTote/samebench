-- migrate:up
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

-- migrate:down
DROP TRIGGER IF EXISTS call_plan ON sessions;
DROP FUNCTION IF EXISTS enforce_call_plan();
