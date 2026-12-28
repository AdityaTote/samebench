import re
from typing import Literal

from pydantic import BaseModel, Field

from src.agent.session.repository import SessionRepository
from src.agent.session.schema import Claim


class MemoryPatch(BaseModel):
    scope: Literal["workspace", "general"]
    patch: str = Field(min_length=1, max_length=1000)
    expected_revision: int = Field(ge=0)


_NEGATED_MEMORY = re.compile(
    r"(?:\b(?:don['\u2019]?t|do\s+not|never|stop)\s+(?:\w+\s+){0,3}(?:remember|save|store|note|keep)\b"
    r"|\bforget\s+(?:this|that|it|everything)\b"
    r"|\b(?:yaad|save|note|dhyan)\s+(?:\w+\s+){0,2}(?:mat|nahi|nahin|na)\b"
    r"|\b(?:mat|nahi|nahin)\s+(?:yaad|save|note|dhyan)\b"
    r"|\bbhool\s+jao\b"
    r"|(?:याद|सेव|नोट|ध्यान)\s+(?:\S+\s+){0,2}(?:मत|नहीं)"
    r"|(?:मत|नहीं)\s+(?:याद|सेव|नोट|ध्यान)"
    r"|भूल\s+जाओ)",
    re.I,
)

_TEMPORARY_SCOPE = re.compile(
    r"(?:\b(?:just|only)\s+(?:for\s+)?(?:this\s+(?:session|call|chat|lesson|conversation)|today|now)\b"
    r"|\bfor\s+(?:this\s+(?:session|call|chat|lesson|conversation)|today|now)\b"
    r"|\btemporar(?:y|ily)\b"
    r"|\b(?:sirf\s+)?(?:aaj|abhi|is\s+(?:session|call|chat|baat))\s+ke\s+liye\b"
    r"|(?:सिर्फ\s+)?(?:आज|अभी|इस\s+(?:सेशन|कॉल|चैट))\s+के\s+लिए)",
    re.I,
)

_EXPLICIT_PERSISTENT_MEMORY = re.compile(
    r"(?:\b(?:remember|save|note\s+that|keep\s+in\s+mind)\b"
    r"|\byaad\s+(?:rakhna|rakho|rakh\s+lo|rakh\s+lena|rakhiye|rakh\s+dijiye)\b"
    r"|\b(?:note|save)\s+(?:kar\s+lo|kar\s+lena|karo|karna|kijiye|kar\s+do|kar\s+dijiye)\b"
    r"|\bdhyan\s+(?:rakhna|rakho|rakh\s+lo)\b"
    r"|\b(?:aage\s+se|agli\s+baar\s+se|agle\s+baar\s+se|hamesha)\b.*"
    r"\b(?:samjhana|samjhao|batana|batao|rakhna|rakho|bolna|dena|do|dijiye|use\s+karna|chahiye|prefer)\b"
    r"|याद\s+(?:रखना|रखो|रख\s+लो|रख\s+लेना|रखिए|रख\s+दीजिए)"
    r"|(?:नोट|सेव)\s+(?:कर\s+लो|कर\s+लेना|करो|करना|कीजिए|कर\s+दो)"
    r"|ध्यान\s+(?:रखना|रखो|रख\s+लो)"
    r"|(?:आगे\s+से|अगली\s+बार\s+से|हमेशा).*(?:समझाना|बताना|रखना|बोलना|देना|दो|दीजिए|चाहिए))",
    re.I,
)


def is_explicit_persistent_memory_request(latest: str | None, patch: str) -> bool:
    """Allow durable memory writes only for explicit, non-negated, non-temporary requests."""
    if not latest or not patch.strip():
        return False
    cleaned_latest = latest.strip()
    if patch.casefold() not in cleaned_latest.casefold():
        return False
    if _NEGATED_MEMORY.search(cleaned_latest) or _TEMPORARY_SCOPE.search(cleaned_latest):
        return False
    return _EXPLICIT_PERSISTENT_MEMORY.search(cleaned_latest) is not None


class Memory:
    def __init__(self, repository: SessionRepository):
        self.repository = repository

    async def update(self, claim: Claim, args: MemoryPatch) -> bool:
        async with self.repository.pool.acquire() as conn, conn.transaction():
            await self.repository.lock_owned(conn, claim)
            # A model may only save a durable correction explicitly spoken by the learner.
            latest = await conn.fetchval(
                """SELECT content FROM transcript_turns WHERE session_id=$1 AND speaker='user'
                   AND is_final ORDER BY sequence_no DESC LIMIT 1""",
                claim.session_id,
            )
            if not is_explicit_persistent_memory_request(latest, args.patch):
                return False
            # A repeated tool decision can carry a newly read revision. Keep
            # the exact same correction from appending a second list item.
            if args.scope == "workspace":
                await conn.execute(
                    """INSERT INTO workspace_memory(workspace_id) VALUES($1)
                       ON CONFLICT DO NOTHING""",
                    claim.workspace_id,
                )
                updated = await conn.fetchval(
                    """UPDATE workspace_memory SET notes_md=notes_md||E'\n- '||$3,
                       revision=revision+1,updated_at=clock_timestamp()
                       WHERE workspace_id=$1 AND revision=$2
                         AND strpos(E'\n'||notes_md||E'\n', E'\n- '||$3||E'\n')=0
                       RETURNING revision""",
                    claim.workspace_id,
                    args.expected_revision,
                    args.patch,
                )
            else:
                updated = await conn.fetchval(
                    """UPDATE user_profiles SET memory_md=memory_md||E'\n- '||$3,
                       memory_revision=memory_revision+1,updated_at=clock_timestamp()
                       WHERE user_id=$1 AND memory_revision=$2
                         AND strpos(E'\n'||memory_md||E'\n', E'\n- '||$3||E'\n')=0
                       RETURNING memory_revision""",
                    claim.user_id,
                    args.expected_revision,
                    args.patch,
                )
            return updated is not None
