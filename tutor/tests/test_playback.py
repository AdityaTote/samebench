from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from src.agent.processors.playback import Playback
from src.agent.session.repository import SessionRepository
from src.agent.session.schema import Claim
from src.agent.session.service import Call


async def test_only_confirmed_playback_is_written(monkeypatch: pytest.MonkeyPatch):
    repository = object.__new__(SessionRepository)
    append = AsyncMock(return_value=1)
    monkeypatch.setattr(repository, "append_turn", append)
    claim = Claim(
        session_id=uuid4(),
        user_id=uuid4(),
        workspace_id=uuid4(),
        owner="test",
        generation=1,
        budget=100,
        duration=0,
    )
    playback = Playback(Call(repository, claim), lambda _: None)
    playback.pending = ["TTL means time to live.", "A second sentence."]
    response = playback.response_id
    await playback.progress("stale", 1)
    await playback.progress(response, 3)
    append.assert_not_awaited()
    await playback.progress(response, 1)
    await playback.progress(response, 1)
    assert append.await_count == 1
    assert append.await_args is not None
    assert append.await_args.args[2] == "TTL means time to live."
    assert playback.confirmed == 1
