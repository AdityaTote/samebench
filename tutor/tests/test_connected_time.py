from unittest.mock import Mock, patch
from uuid import uuid4

from src.agent.session.repository import SessionRepository
from src.agent.session.schema import Claim
from src.agent.session.service import Call


def test_connected_fraction_resumes_without_counting_offline_time():
    claim = Claim(
        session_id=uuid4(),
        user_id=uuid4(),
        workspace_id=uuid4(),
        owner="worker",
        generation=1,
        budget=36,
        duration=0,
    )
    for seconds in (10.8, 15.9, 8.7, 4):
        call = Call(Mock(spec=SessionRepository), claim)
        call.connected_at = 0
        with patch("src.agent.session.service.time.monotonic", return_value=seconds):
            call.stop()
        whole, fraction = divmod(call.connected_ms(), 1000)
        if seconds == 8.7:
            assert (whole, fraction) == (35, 400)
        claim = claim.model_copy(update={"duration": whole, "remainder_ms": fraction})
    assert call.duration() == 36
    assert call.connected_ms() == 36000
