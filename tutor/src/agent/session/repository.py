import json
from uuid import UUID, uuid4

import asyncpg

from src.agent.session.schema import CallError, Claim, Grant
from src.database.pool import DbConnection


class SessionRepository:
    def __init__(self, pool: asyncpg.Pool, lease_seconds: int) -> None:
        self.pool = pool
        self.lease_seconds = lease_seconds

    async def claim(self, grant: Grant) -> Claim:
        owner = str(uuid4())
        async with self.pool.acquire() as conn, conn.transaction():
            row = await conn.fetchrow(
                """SELECT s.*, u.status AS user_status, u.deleted_at AS user_deleted,
                          w.deleted_at AS workspace_deleted, e.active_session_id
                   FROM sessions s JOIN users u ON u.id=s.user_id
                   JOIN workspaces w ON w.id=s.workspace_id AND w.user_id=s.user_id
                   LEFT JOIN user_entitlements e ON e.user_id=s.user_id
                   WHERE s.id=$1 FOR UPDATE OF s""",
                grant.session_id,
            )
            if (
                row is None
                or row["user_id"] != grant.sub
                or row["workspace_id"] != grant.workspace_id
                or row["user_status"] != "active"
                or row["user_deleted"] is not None
                or row["workspace_deleted"] is not None
                or row["active_session_id"] != grant.session_id
            ):
                raise CallError("GRANT_SCOPE_MISMATCH", 403)
            now = await conn.fetchval("SELECT clock_timestamp()")
            deadline = (
                row["setup_expires_at"] if row["status"] == "connecting" else row["reconnect_until"]
            )
            if (
                row["status"] not in ("connecting", "reconnecting")
                or deadline is None
                or deadline <= now
                or row["grant_id"] != grant.jti
                or row["grant_expires_at"] <= now
            ):
                raise CallError("SESSION_NOT_JOINABLE")
            if row["grant_consumed_at"] is not None:
                raise CallError("GRANT_ALREADY_USED")
            if row["lease_until"] is not None and row["lease_until"] > now:
                raise CallError("CALL_IN_PROGRESS")
            generation = await conn.fetchval(
                """UPDATE sessions SET grant_consumed_at=$2, lease_owner=$3,
                   lease_generation=lease_generation+1,
                   lease_until=$2::timestamptz+($4::int*interval '1 second'), updated_at=$2
                   WHERE id=$1 RETURNING lease_generation""",
                grant.session_id,
                now,
                owner,
                self.lease_seconds,
            )
            # A committed turn can extend beyond the last durable clock checkpoint.
            transcript_offset_ms = await conn.fetchval(
                """SELECT coalesce(max(coalesce(end_ms,start_ms)),0)
                   FROM transcript_turns WHERE session_id=$1 AND is_final""",
                grant.session_id,
            )
            return Claim(
                session_id=grant.session_id,
                user_id=grant.sub,
                workspace_id=grant.workspace_id,
                owner=owner,
                generation=generation,
                budget=row["budget_seconds"],
                duration=row["duration_seconds"],
                remainder_ms=row["duration_remainder_ms"],
                transcript_offset_ms=transcript_offset_ms,
                reconnecting=row["status"] == "reconnecting",
            )

    @staticmethod
    async def lock_owned(conn: DbConnection, claim: Claim) -> asyncpg.Record:
        row = await conn.fetchrow("SELECT * FROM sessions WHERE id=$1 FOR UPDATE", claim.session_id)
        now = await conn.fetchval("SELECT clock_timestamp()")
        if (
            row is None
            or row["lease_owner"] != claim.owner
            or row["lease_generation"] != claim.generation
            or row["lease_until"] <= now
            or row["status"] not in ("connecting", "active", "reconnecting")
        ):
            raise CallError("LEASE_LOST")
        return row

    async def activate(self, claim: Claim) -> None:
        async with self.pool.acquire() as conn, conn.transaction():
            row = await self.lock_owned(conn, claim)
            deadline = (
                row["setup_expires_at"] if row["status"] == "connecting" else row["reconnect_until"]
            )
            if row["status"] not in (
                "connecting",
                "reconnecting",
            ) or deadline <= await conn.fetchval("SELECT clock_timestamp()"):
                raise CallError("SESSION_NOT_JOINABLE")
            await conn.execute(
                """UPDATE sessions SET status='active',
                   started_at=coalesce(started_at,clock_timestamp()),
                   reconnect_until=NULL, updated_at=clock_timestamp() WHERE id=$1""",
                claim.session_id,
            )

    async def checkpoint(self, claim: Claim, duration: int, remainder_ms: int = 0) -> None:
        async with self.pool.acquire() as conn, conn.transaction():
            await self.lock_owned(conn, claim)
            eligible = await conn.fetchval(
                """SELECT EXISTS(SELECT 1 FROM users u
                   JOIN workspaces w ON w.user_id=u.id
                   JOIN user_entitlements e ON e.user_id=u.id
                   WHERE u.id=$1 AND w.id=$2 AND e.active_session_id=$3
                   AND u.status='active' AND u.deleted_at IS NULL AND w.deleted_at IS NULL)""",
                claim.user_id,
                claim.workspace_id,
                claim.session_id,
            )
            if not eligible:
                raise CallError("ACCESS_REVOKED", 403)

            await conn.execute(
                """UPDATE sessions SET duration_seconds=greatest(duration_seconds,$2),
                   duration_remainder_ms=CASE WHEN $2 > duration_seconds THEN $4::smallint
                       WHEN $2 = duration_seconds THEN greatest(duration_remainder_ms,$4::smallint)
                       ELSE duration_remainder_ms END,
                   lease_until=clock_timestamp()+($3::int*interval '1 second'),
                   updated_at=clock_timestamp() WHERE id=$1""",
                claim.session_id,
                duration,
                self.lease_seconds,
                remainder_ms,
            )

    async def release(self, claim: Claim, duration: int, remainder_ms: int = 0) -> None:
        async with self.pool.acquire() as conn, conn.transaction():
            await self.lock_owned(conn, claim)
            await self._save_checkpoint(conn, claim.session_id)
            await conn.execute(
                """UPDATE sessions SET status=CASE WHEN status='active'
                   THEN 'reconnecting' ELSE status END,
                   reconnect_until=CASE WHEN status='active'
                   THEN clock_timestamp()+interval '30 seconds'
                   ELSE reconnect_until END, duration_seconds=greatest(duration_seconds,$2),
                   duration_remainder_ms=CASE WHEN $2 > duration_seconds THEN $3::smallint
                       WHEN $2 = duration_seconds THEN greatest(duration_remainder_ms,$3::smallint)
                       ELSE duration_remainder_ms END,
                   lease_generation=lease_generation+1, lease_owner=NULL, lease_until=NULL,
                   grant_id=NULL, grant_expires_at=NULL, grant_consumed_at=NULL,
                   updated_at=clock_timestamp() WHERE id=$1""",
                claim.session_id,
                duration,
                remainder_ms,
            )

    @staticmethod
    async def _save_checkpoint(conn: DbConnection, session_id: UUID) -> None:
        rows = await conn.fetch(
            """SELECT sequence_no,speaker,content FROM transcript_turns
               WHERE session_id=$1 AND is_final ORDER BY sequence_no DESC LIMIT 20""",
            session_id,
        )
        if not rows:
            return
        through = rows[0]["sequence_no"]
        if (
            await conn.fetchval(
                """SELECT count(*) FROM transcript_turns WHERE session_id=$1
               AND sequence_no <= $2 AND is_final""",
                session_id,
                through,
            )
            != through
        ):
            return
        state = "## Recent confirmed exchange\n" + "\n".join(
            f"- {row['speaker']}: {row['content'][:800]}" for row in reversed(rows)
        )
        await conn.execute(
            """INSERT INTO session_memory(session_id,through_seq,state_md,revision)
               VALUES($1,$2,$3,1) ON CONFLICT(session_id) DO UPDATE
               SET through_seq=excluded.through_seq,state_md=excluded.state_md,
                   revision=session_memory.revision+1,updated_at=clock_timestamp()
               WHERE session_memory.through_seq < excluded.through_seq""",
            session_id,
            through,
            state,
        )

    async def append_turn(
        self,
        claim: Claim,
        speaker: str,
        content: str,
        start_ms: int,
        end_ms: int,
        interrupted: bool = False,
        citations: list[dict[str, object]] | None = None,
    ) -> int:
        async with self.pool.acquire() as conn, conn.transaction():
            row = await self.lock_owned(conn, claim)
            if row["status"] != "active":
                raise CallError("SESSION_NOT_ACTIVE")
            sequence = await conn.fetchval(
                """INSERT INTO transcript_turns(session_id,sequence_no,speaker,content,
                   start_ms,end_ms,interrupted,is_final,citations)
                   SELECT $1,coalesce(max(sequence_no),0)+1,$2,$3,$4,$5,$6,true,$7::jsonb
                   FROM transcript_turns WHERE session_id=$1 RETURNING sequence_no""",
                claim.session_id,
                speaker,
                content,
                start_ms,
                end_ms,
                interrupted,
                json.dumps(citations or []),
            )
            return int(sequence)

    async def save_confirmed_agent(
        self,
        claim: Claim,
        turn_id: UUID,
        content: str,
        start_ms: int,
        end_ms: int,
        citations: list[dict[str, object]],
    ) -> int:
        """Create or extend the same assistant turn with its settled prefix."""
        async with self.pool.acquire() as conn, conn.transaction():
            row = await self.lock_owned(conn, claim)
            if row["status"] != "active":
                raise CallError("SESSION_NOT_ACTIVE")
            sequence = await conn.fetchval(
                """INSERT INTO transcript_turns(id,session_id,sequence_no,speaker,content,
                   start_ms,end_ms,is_final,citations)
                   SELECT $1,$2,coalesce(max(sequence_no),0)+1,'agent',$3,$4,$5,true,$6::jsonb
                   FROM transcript_turns WHERE session_id=$2
                   ON CONFLICT(id) DO UPDATE SET content=excluded.content,
                     end_ms=greatest(transcript_turns.end_ms,excluded.end_ms),
                     citations=excluded.citations
                   WHERE transcript_turns.session_id=excluded.session_id
                     AND transcript_turns.speaker='agent' AND transcript_turns.is_final
                     AND left(excluded.content,length(transcript_turns.content))
                         = transcript_turns.content
                   RETURNING sequence_no""",
                turn_id,
                claim.session_id,
                content,
                start_ms,
                end_ms,
                json.dumps(citations),
            )
            if sequence is None:
                raise CallError("TRANSCRIPT_CONFLICT")
            return int(sequence)

    async def mark_interrupted(self, claim: Claim, sequence: int) -> None:
        async with self.pool.acquire() as conn, conn.transaction():
            await self.lock_owned(conn, claim)
            await conn.execute(
                """UPDATE transcript_turns SET interrupted=true WHERE session_id=$1
                   AND sequence_no=$2 AND speaker='agent' AND is_final""",
                claim.session_id,
                sequence,
            )

    async def finish(self, claim: Claim, duration: int, reason: str) -> None:
        async with self.pool.acquire() as conn, conn.transaction():
            row = await self.lock_owned(conn, claim)
            await self._seal(conn, row, duration, reason, "ended")

    @staticmethod
    async def _seal(
        conn: DbConnection, row: asyncpg.Record, duration: int, reason: str, status: str
    ) -> None:
        sid = row["id"]
        duration = max(row["duration_seconds"], min(duration, row["budget_seconds"]))
        await conn.execute("DELETE FROM transcript_turns WHERE session_id=$1 AND NOT is_final", sid)
        await SessionRepository._save_checkpoint(conn, sid)
        await conn.execute(
            """UPDATE sessions SET status=$2,duration_seconds=$3,duration_remainder_ms=0,
               end_reason=$4,
               ended_at=clock_timestamp(),updated_at=clock_timestamp(),
               grant_id=NULL,grant_expires_at=NULL,grant_consumed_at=NULL,
               lease_owner=NULL,lease_until=NULL,reconnect_until=NULL,
               lease_generation=lease_generation+1 WHERE id=$1""",
            sid,
            status,
            duration,
            reason,
        )
        await conn.execute(
            """INSERT INTO usage_events(user_id,workspace_id,session_id,deduplication_key,
               usage_type,quantity,unit) VALUES($1,$2,$3,$4,'voice_duration',$5,'seconds')""",
            row["user_id"],
            row["workspace_id"],
            sid,
            f"voice_duration:{sid}",
            duration,
        )
        key = f"session.completed:{sid}"
        envelope = {
            "event_type": "session.completed",
            "aggregate_id": str(sid),
            "deduplication_key": key,
            "payload": {"version": 1, "session_id": str(sid)},
        }
        await conn.execute(
            """INSERT INTO outbox_events(event_type,aggregate_id,correlation_id,deduplication_key,
               exchange_name,routing_key,payload) VALUES('session.completed',$1,$2,$3,
               'samebench.events','session.completed.v1',$4::jsonb)""",
            sid,
            uuid4(),
            key,
            json.dumps(envelope),
        )

    async def recover(self) -> None:
        async with self.pool.acquire() as conn, conn.transaction():
            rows = await conn.fetch(
                """SELECT * FROM sessions WHERE status IN ('connecting','active','reconnecting')
                   AND ((lease_until IS NOT NULL AND lease_until<=clock_timestamp())
                     OR (lease_owner IS NULL AND (
                       (status='connecting' AND setup_expires_at<=clock_timestamp())
                       OR (status='reconnecting' AND reconnect_until<=clock_timestamp()))))
                   ORDER BY updated_at LIMIT 20 FOR UPDATE SKIP LOCKED"""
            )
            for row in rows:
                now = await conn.fetchval("SELECT clock_timestamp()")
                status = row["status"]
                if status == "connecting" and row["setup_expires_at"] <= now:
                    await self._seal(conn, row, 0, "setup_timeout", "failed")
                elif status == "reconnecting" and row["reconnect_until"] <= now:
                    await self._seal(
                        conn, row, row["duration_seconds"], "reconnect_timeout", "ended"
                    )
                else:
                    await conn.execute(
                        """UPDATE sessions SET status=CASE WHEN status='active'
                           THEN 'reconnecting' ELSE status END,
                           reconnect_until=CASE WHEN status='active'
                           THEN clock_timestamp()+interval '30 seconds' ELSE reconnect_until END,
                           lease_owner=NULL,lease_until=NULL,lease_generation=lease_generation+1,
                           grant_id=NULL,grant_expires_at=NULL,grant_consumed_at=NULL,
                           updated_at=clock_timestamp() WHERE id=$1""",
                        row["id"],
                    )

    async def meter(
        self, claim: Claim, key: str, usage_type: str, model: str, quantity: float, unit: str
    ) -> None:
        async with self.pool.acquire() as conn, conn.transaction():
            await self.lock_owned(conn, claim)
            await conn.execute(
                """INSERT INTO usage_events(user_id,workspace_id,session_id,deduplication_key,
                   usage_type,provider,model,quantity,unit)
                   VALUES($1,$2,$3,$4,$5,'sarvam',$6,$7,$8)
                   ON CONFLICT(deduplication_key) DO NOTHING""",
                claim.user_id,
                claim.workspace_id,
                claim.session_id,
                key,
                usage_type,
                model,
                quantity,
                unit,
            )
