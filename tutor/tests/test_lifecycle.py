import asyncio
import json
import os
from pathlib import Path
from uuid import uuid4

import asyncpg
import pytest
from pipecat.transports.smallwebrtc.connection import SmallWebRTCConnection
from pydantic import SecretStr

from src.agent.pipelines.voice import build_voice
from src.agent.retrieval.memory import Memory, MemoryPatch
from src.agent.retrieval.service import Retrieval, SearchArgs
from src.agent.session.repository import SessionRepository
from src.agent.session.schema import CallError, Claim, Grant
from src.agent.session.service import Call
from src.config import Settings


@pytest.mark.integration
async def test_claim_reconnect_and_finish():
    dsn = os.getenv("TUTOR_TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("TUTOR_TEST_DATABASE_URL requires an isolated migrated PostgreSQL")

    async def fixture(query: str) -> list[float]:
        assert query == "TTL"
        return [1.0] + [0.0] * 767

    pool = await asyncpg.create_pool(dsn, min_size=1, max_size=4)
    repository = SessionRepository(pool, 15)
    user, workspace, session, grant = (uuid4() for _ in range(4))
    try:
        async with pool.acquire() as conn:
            await conn.execute(
                "INSERT INTO users(id,email) VALUES($1,$2)", user, f"{user}@example.test"
            )
            await conn.execute(
                "INSERT INTO user_entitlements(user_id,access_mode) VALUES($1,'free')", user
            )
            await conn.execute(
                "INSERT INTO workspaces(id,user_id,title) VALUES($1,$2,'Test')", workspace, user
            )
            await conn.execute(
                "INSERT INTO sessions(id,user_id,workspace_id) VALUES($1,$2,$3)",
                session,
                user,
                workspace,
            )
            await conn.execute(
                """UPDATE sessions SET status='connecting',
                setup_expires_at=now()+interval '90 seconds',
                grant_id=$2,grant_expires_at=now()+interval '60 seconds' WHERE id=$1""",
                session,
                grant,
            )
        token = Grant(sub=user, workspace_id=workspace, session_id=session, jti=grant)
        results = await asyncio.gather(
            repository.claim(token), repository.claim(token), return_exceptions=True
        )
        winners = [result for result in results if isinstance(result, Claim)]
        assert len(winners) == 1
        assert any(isinstance(result, CallError) for result in results)
        first = winners[0]
        asset = os.getenv("TUTOR_TEST_INDIC_MODEL")
        if asset:
            settings = Settings(  # pyright: ignore[reportCallIssue]
                database_url=SecretStr(dsn),
                voice_token_public_key_b64=SecretStr("fixture"),
                worker_probe_token=SecretStr("probe"),
                worker_metrics_token=SecretStr("metrics"),
                sarvam_api_key=SecretStr("fixture"),
                indic_smart_turn_model_path=Path(asset),
            )
            connection = SmallWebRTCConnection(ice_servers=[])
            try:
                worker, playback = await build_voice(
                    Call(repository, first),
                    connection,
                    Retrieval(repository, fixture),
                    settings,
                )
                assert worker is not None and playback is not None
            finally:
                await connection.disconnect()
        await repository.activate(first)
        vector = [1.0] + [0.0] * 767
        other_user, other_workspace = uuid4(), uuid4()
        own_source, foreign_source = uuid4(), uuid4()
        async with pool.acquire() as conn, conn.transaction():
            await conn.execute(
                "INSERT INTO users(id,email) VALUES($1,$2)",
                other_user,
                f"{other_user}@example.test",
            )
            await conn.execute(
                "INSERT INTO workspaces(id,user_id,title) VALUES($1,$2,'Other')",
                other_workspace,
                other_user,
            )
            for source, scope in ((own_source, workspace), (foreign_source, other_workspace)):
                revision = uuid4()
                await conn.execute(
                    "INSERT INTO sources(id,workspace_id,title) VALUES($1,$2,'TTL')", source, scope
                )
                await conn.execute(
                    """INSERT INTO source_versions(id,workspace_id,source_id,version,input_kind,
                       inline_text,status,ready_at,embedding_profile)
                       VALUES($1,$2,$3,1,'paste','TTL means time to live','ready',now(),
                       'multilingual-e5-base:768:search:v1')""",
                    revision,
                    scope,
                    source,
                )
                await conn.execute("UPDATE sources SET active_version=1 WHERE id=$1", source)
                await conn.execute(
                    """INSERT INTO chunks(id,workspace_id,source_version_id,ordinal,content,
                       search_text,locations,input_fingerprint,embedding)
                       VALUES($1,$2,$3,1,'TTL means time to live','TTL means time to live',
                       '[{"page":1}]','fixture',$4::vector)""",
                    uuid4(),
                    scope,
                    revision,
                    json.dumps(vector),
                )

        retrieval = Retrieval(repository, fixture)
        passages = await retrieval.search(first, SearchArgs(query="TTL"))
        assert [p["source_id"] for p in passages] == [str(own_source)]
        assert not await retrieval.search(
            first, SearchArgs(query="TTL", source_ids=[foreign_source])
        )
        with pytest.raises(CallError, match="GRANT_SCOPE_MISMATCH"):
            await repository.claim(token.model_copy(update={"sub": other_user}))
        learner_text = "Explain in Hinglish. Remember that worked examples help."
        await repository.append_turn(first, "user", learner_text, 4600, 5500)
        patch = MemoryPatch(scope="workspace", patch="worked examples help", expected_revision=0)
        memory = Memory(repository)
        assert await memory.update(first, patch)
        assert not await memory.update(first, patch)
        assert not await memory.update(first, patch.model_copy(update={"expected_revision": 1}))
        await repository.release(first, 5, 350)
        with pytest.raises(CallError, match="LEASE_LOST"):
            await repository.checkpoint(first, 6)
        replacement = uuid4()
        async with pool.acquire() as conn:
            await conn.execute(
                "UPDATE sessions SET grant_id=$2,grant_expires_at=reconnect_until WHERE id=$1",
                session,
                replacement,
            )
        second = await repository.claim(token.model_copy(update={"jti": replacement}))
        assert second.duration == 5 and second.budget == first.budget
        assert second.remainder_ms == 350
        assert second.reconnecting
        assert not await retrieval.history(second)
        assert await retrieval.session_language(second) == "hinglish"
        assert Call(repository, second).offset_ms() == 5500
        await repository.activate(second)
        turn_id = uuid4()
        sequence = await repository.save_confirmed_agent(
            second, turn_id, "Time to live.", 5500, 5600, []
        )
        assert (
            await repository.save_confirmed_agent(
                second, turn_id, "Time to live. It expires.", 5500, 6000, []
            )
            == sequence
        )
        assert (
            await repository.save_confirmed_agent(
                second, turn_id, "Time to live. It expires.", 5500, 6000, []
            )
            == sequence
        )
        await repository.mark_interrupted(second, sequence)
        await repository.meter(
            second, f"fixture:{session}", "tts_audio", "bulbul:v4-flash", 0.5, "seconds"
        )
        await repository.meter(
            second, f"fixture:{session}", "tts_audio", "bulbul:v4-flash", 0.5, "seconds"
        )
        await repository.finish(second, 10, "user_hangup")
        with pytest.raises(CallError, match="LEASE_LOST"):
            await repository.finish(second, 10, "user_hangup")
        async with pool.acquire() as conn:
            assert (
                await conn.fetchval(
                    "SELECT voice_used_seconds FROM user_entitlements WHERE user_id=$1", user
                )
                == 10
            )
            assert (
                await conn.fetchval(
                    "SELECT count(*) FROM usage_events WHERE session_id=$1 "
                    "AND usage_type='voice_duration'",
                    session,
                )
                == 1
            )
            assert (
                await conn.fetchval(
                    "SELECT count(*) FROM outbox_events WHERE aggregate_id=$1", session
                )
                == 1
            )
            rows = await conn.fetch(
                "SELECT sequence_no,speaker,content,interrupted FROM transcript_turns "
                "WHERE session_id=$1 AND is_final ORDER BY sequence_no",
                session,
            )
            assert [tuple(row) for row in rows] == [
                (1, "user", learner_text, False),
                (2, "agent", "Time to live. It expires.", True),
            ]
            checkpoint = await conn.fetchrow(
                "SELECT through_seq,state_md FROM session_memory WHERE session_id=$1",
                session,
            )
            assert checkpoint and checkpoint["through_seq"] == 2
            assert "agent: Time to live." in checkpoint["state_md"]
        abandoned, abandoned_grant = uuid4(), uuid4()
        async with pool.acquire() as conn:
            await conn.execute(
                "INSERT INTO sessions(id,user_id,workspace_id) VALUES($1,$2,$3)",
                abandoned,
                user,
                workspace,
            )
            await conn.execute(
                """UPDATE sessions SET status='connecting',
                   setup_expires_at=now()+interval '90 seconds',
                   grant_id=$2,grant_expires_at=now()+interval '60 seconds' WHERE id=$1""",
                abandoned,
                abandoned_grant,
            )
        abandoned_claim = await repository.claim(
            token.model_copy(update={"session_id": abandoned, "jti": abandoned_grant})
        )
        await repository.activate(abandoned_claim)
        await repository.checkpoint(abandoned_claim, 4)
        async with pool.acquire() as conn:
            await conn.execute(
                "UPDATE sessions SET lease_until=now()-interval '1 second' WHERE id=$1", abandoned
            )
        await repository.recover()
        with pytest.raises(CallError, match="LEASE_LOST"):
            await repository.checkpoint(abandoned_claim, 5)
        async with pool.acquire() as conn:
            assert (
                await conn.fetchval("SELECT status FROM sessions WHERE id=$1", abandoned)
                == "reconnecting"
            )
            await conn.execute(
                "UPDATE sessions SET reconnect_until=now()-interval '1 second' WHERE id=$1",
                abandoned,
            )
        await repository.recover()
        async with pool.acquire() as conn:
            assert (
                await conn.fetchval("SELECT duration_seconds FROM sessions WHERE id=$1", abandoned)
                == 4
            )
            assert (
                await conn.fetchval("SELECT status FROM sessions WHERE id=$1", abandoned) == "ended"
            )
            assert (
                await conn.fetchval(
                    "SELECT voice_used_seconds FROM user_entitlements WHERE user_id=$1", user
                )
                == 14
            )
    finally:
        await pool.close()
