from typing import Literal

from pydantic import BaseModel, Field

from src.agent.session.repository import SessionRepository
from src.agent.session.schema import Claim


class MemoryPatch(BaseModel):
    scope: Literal["workspace", "general"]
    patch: str = Field(min_length=1, max_length=1000)
    expected_revision: int = Field(ge=0)


class Memory:
    def __init__(self, repository: SessionRepository):
        self.repository = repository

    async def update(self, claim: Claim, args: MemoryPatch) -> bool:
        async with self.repository.pool.acquire() as conn, conn.transaction():
            await self.repository.lock_owned(conn, claim)
            # A model may only save a correction explicitly spoken by the learner.
            latest = await conn.fetchval(
                """SELECT content FROM transcript_turns WHERE session_id=$1 AND speaker='user'
                   AND is_final ORDER BY sequence_no DESC LIMIT 1""",
                claim.session_id,
            )
            if (
                not latest
                or args.patch.casefold() not in latest.casefold()
                or not any(word in latest.casefold() for word in ("remember", "save", "note that"))
            ):
                return False
            if args.scope == "workspace":
                await conn.execute(
                    """INSERT INTO workspace_memory(workspace_id) VALUES($1)
                       ON CONFLICT DO NOTHING""",
                    claim.workspace_id,
                )
                updated = await conn.fetchval(
                    """UPDATE workspace_memory SET notes_md=notes_md||E'\n- '||$3,
                       revision=revision+1,updated_at=clock_timestamp()
                       WHERE workspace_id=$1 AND revision=$2 RETURNING revision""",
                    claim.workspace_id,
                    args.expected_revision,
                    args.patch,
                )
            else:
                updated = await conn.fetchval(
                    """UPDATE user_profiles SET memory_md=memory_md||E'\n- '||$3,
                       memory_revision=memory_revision+1,updated_at=clock_timestamp()
                       WHERE user_id=$1 AND memory_revision=$2 RETURNING memory_revision""",
                    claim.user_id,
                    args.expected_revision,
                    args.patch,
                )
            return updated is not None
