import json
import math
from collections.abc import Awaitable, Callable
from uuid import UUID

from pydantic import BaseModel, Field
from samebench_e5 import PROFILE

from src.agent.processors.speech import detect_language_switch
from src.agent.session.repository import SessionRepository
from src.agent.session.schema import Claim


class SearchArgs(BaseModel):
    query: str = Field(min_length=1, max_length=2000)
    source_ids: list[UUID] | None = Field(default=None, max_length=40)


class Retrieval:
    def __init__(
        self, repository: SessionRepository, embed: Callable[[str], Awaitable[list[float]]]
    ):
        self.repository = repository
        self.embed = embed

    async def session_language(self, claim: Claim) -> str | None:
        """Recover an explicit language choice from settled learner turns."""
        async with self.repository.pool.acquire() as conn, conn.transaction():
            await self.repository.lock_owned(conn, claim)
            async for turn in conn.cursor(
                """SELECT content FROM transcript_turns
                   WHERE session_id=$1 AND speaker='user' AND is_final
                   ORDER BY sequence_no DESC""",
                claim.session_id,
            ):
                style = detect_language_switch(turn["content"])
                if style is not None:
                    return style
        return None

    async def search(self, claim: Claim, args: SearchArgs) -> list[dict[str, object]]:
        async with self.repository.pool.acquire() as conn, conn.transaction():
            await self.repository.lock_owned(conn, claim)
        vector = await self.embed(args.query)
        if (
            len(vector) != 768
            or not all(math.isfinite(x) for x in vector)
            or math.hypot(*vector) < 1e-30
        ):
            raise ValueError("Invalid query embedding")
        async with self.repository.pool.acquire() as conn, conn.transaction():
            await self.repository.lock_owned(conn, claim)
            rows = await conn.fetch(
                """WITH eligible AS (
                    SELECT c.* FROM visible_chunks c JOIN workspaces w ON w.id=c.workspace_id
                    JOIN users u ON u.id=w.user_id
                    WHERE w.user_id=$1 AND c.workspace_id=$2 AND u.status='active'
                    AND u.deleted_at IS NULL
                    AND c.embedding_profile=$6
                    AND ($4::uuid[] IS NULL OR c.source_id=ANY($4))
                ), semantic AS (
                    SELECT id, row_number() OVER (ORDER BY embedding <=> $3::vector,id) AS rank
                    FROM eligible ORDER BY rank LIMIT 8
                ), keyword AS (
                    SELECT id, row_number() OVER (ORDER BY ts_rank_cd(search_vector,
                        plainto_tsquery('simple',$5)) DESC,id) AS rank
                    FROM eligible WHERE search_vector @@ plainto_tsquery('simple',$5)
                    ORDER BY rank LIMIT 8
                ), merged AS (
                    SELECT id,sum(score) score FROM (
                        SELECT id,1.0/(60+rank) score FROM semantic UNION ALL
                        SELECT id,1.0/(60+rank) score FROM keyword
                    ) ranked GROUP BY id
                )
                SELECT e.id,e.source_id,e.version,e.title,e.content,e.locations
                FROM merged m JOIN eligible e ON m.id=e.id ORDER BY m.score DESC,e.id LIMIT 8""",
                claim.user_id,
                claim.workspace_id,
                json.dumps(vector),
                args.source_ids,
                args.query,
                PROFILE,
            )
        return [
            {
                "chunk_id": str(r["id"]),
                "source_id": str(r["source_id"]),
                "version": r["version"],
                "title": r["title"],
                "content": r["content"],
                "locations": json.loads(r["locations"]),
            }
            for r in rows
        ]

    async def context(self, claim: Claim) -> dict[str, object]:
        async with self.repository.pool.acquire() as conn, conn.transaction():
            await self.repository.lock_owned(conn, claim)
            row = await conn.fetchrow(
                """SELECT w.title,w.learning_objective,w.custom_instructions,p.preferred_language,
                   p.preferences,p.memory_md,p.memory_revision,m.notes_md,m.learning_state_md,
                   m.revision AS workspace_revision,s.initial_instruction,
                   sm.state_md,sm.through_seq
                   FROM workspaces w JOIN sessions s ON s.workspace_id=w.id
                   JOIN users u ON u.id=w.user_id LEFT JOIN user_profiles p ON p.user_id=u.id
                   LEFT JOIN workspace_memory m ON m.workspace_id=w.id
                   LEFT JOIN session_memory sm ON sm.session_id=s.id
                   WHERE s.id=$1 AND w.user_id=$2 AND w.deleted_at IS NULL
                   AND u.status='active' AND u.deleted_at IS NULL""",
                claim.session_id,
                claim.user_id,
            )
            if row is None:
                raise ValueError("Call context unavailable")
            return dict(row)

    async def history(self, claim: Claim) -> list[dict[str, str]]:
        async with self.repository.pool.acquire() as conn, conn.transaction():
            await self.repository.lock_owned(conn, claim)
            rows = await conn.fetch(
                """SELECT speaker,content FROM transcript_turns WHERE session_id=$1 AND is_final
                   AND sequence_no > coalesce((SELECT through_seq FROM session_memory
                       WHERE session_id=$1),0)
                   ORDER BY sequence_no DESC LIMIT 40""",
                claim.session_id,
            )
        return [
            {"role": "user" if r["speaker"] == "user" else "assistant", "content": r["content"]}
            for r in reversed(rows)
        ]

    async def sources(self, claim: Claim) -> list[dict[str, object]]:
        async with self.repository.pool.acquire() as conn, conn.transaction():
            await self.repository.lock_owned(conn, claim)
            rows = await conn.fetch(
                """SELECT c.source_id,c.title,c.target_version,c.active_version,c.target_status,
                          c.stage,c.job_status,c.is_searchable,c.latest_is_searchable
                   FROM source_catalog c JOIN workspaces w ON w.id=c.workspace_id
                   JOIN users u ON u.id=w.user_id WHERE c.workspace_id=$1 AND w.user_id=$2
                   AND u.status='active' AND u.deleted_at IS NULL AND w.deleted_at IS NULL
                   LIMIT 100""",
                claim.workspace_id,
                claim.user_id,
            )
            return [json.loads(json.dumps(dict(row), default=str)) for row in rows]
