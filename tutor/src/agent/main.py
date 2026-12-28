import asyncio
from contextlib import suppress

import structlog
from pipecat.transports.smallwebrtc.connection import SmallWebRTCConnection
from pipecat.workers.runner import WorkerRunner

from src.agent.pipelines.voice import build_voice
from src.agent.retrieval.service import Retrieval
from src.agent.session.repository import SessionRepository
from src.agent.session.schema import CallError, Grant
from src.agent.session.service import Call
from src.config import Settings

logger = structlog.get_logger(__name__)


class Registry:
    def __init__(self, repository: SessionRepository, retrieval: Retrieval, settings: Settings):
        self.repository = repository
        self.retrieval = retrieval
        self.settings = settings
        self.calls: dict[str, tuple[Call, asyncio.Task[None]]] = {}
        self.admission = asyncio.Lock()
        self.draining = False

    async def negotiate(self, grant: Grant, sdp: str) -> dict[str, str]:
        async with self.admission:
            if self.draining or len(self.calls) >= self.settings.max_calls:
                raise CallError("CAPACITY_UNAVAILABLE", 503)
            claim = await self.repository.claim(grant)
            call = Call(self.repository, claim)
            supervisor = asyncio.create_task(call.supervise())
            connection = SmallWebRTCConnection(
                ice_servers=self.settings.ice_servers,
                connection_timeout_secs=self.settings.peer_connection_timeout_seconds,
            )
            try:
                worker, playback = await build_voice(
                    call, connection, self.retrieval, self.settings
                )

                @connection.event_handler("connected")
                async def connected(_connection: SmallWebRTCConnection) -> None:
                    try:
                        await call.activate()
                    except Exception:
                        call.stop()

                @connection.event_handler("disconnected")
                @connection.event_handler("closed")
                @connection.event_handler("failed")
                async def dropped(_connection: SmallWebRTCConnection) -> None:
                    call.stop()

                @connection.event_handler("app-message")
                async def message(_connection: SmallWebRTCConnection, data: object) -> None:
                    if not isinstance(data, dict):
                        return
                    msg_type = data.get("type")
                    if call.connected_at is None or (
                        call.stopped.is_set() and msg_type != "playback.progress"
                    ):
                        if msg_type == "playback.progress":
                            logger.warning(
                                "playback_progress_dropped",
                                session_id=str(call.claim.session_id),
                                reason="stopped" if call.stopped.is_set() else "not_connected",
                            )
                        return
                    if msg_type == "call.hangup" and isinstance(data.get("request_id"), str):
                        async with playback.lock:
                            call.stop("user_hangup")
                    elif msg_type == "playback.progress":
                        rid, segment = data.get("response_id"), data.get("segment")
                        ssrc, timestamp = data.get("ssrc"), data.get("rtp_timestamp")
                        if (
                            isinstance(rid, str)
                            and type(segment) is int
                            and type(ssrc) is int
                            and 0 <= ssrc < 2**32
                            and type(timestamp) is int
                            and 0 <= timestamp < 2**32
                        ):
                            await playback.progress(rid, segment, ssrc, timestamp)
                        else:
                            logger.warning(
                                "playback_progress_dropped",
                                session_id=str(call.claim.session_id),
                                reason="invalid_payload",
                                response_id_type=type(rid).__name__,
                                segment_type=type(segment).__name__,
                            )

                async with asyncio.timeout(self.settings.peer_connection_timeout_seconds):
                    try:
                        await connection.initialize(sdp, "offer")
                    except (ValueError, AssertionError) as exc:
                        raise CallError("INVALID_SDP", 422) from exc
                answer = connection.get_answer()
                if supervisor.done() or call.stopped.is_set():
                    raise CallError("LEASE_LOST")
                if not answer:
                    raise CallError("INVALID_SDP", 422)

                async def run() -> None:
                    runner = WorkerRunner(handle_sigint=False, handle_sigterm=False)
                    pipeline = asyncio.create_task(runner.run(worker))
                    stopped = asyncio.create_task(call.stopped.wait())
                    try:
                        await asyncio.wait(
                            (pipeline, supervisor, stopped), return_when=asyncio.FIRST_COMPLETED
                        )
                    finally:
                        call.stop()
                        supervisor.cancel()
                        stopped.cancel()
                        with suppress(Exception):
                            await worker.cancel()
                        await asyncio.gather(pipeline, supervisor, stopped, return_exceptions=True)
                        try:
                            await playback.settle()
                            await call.settle(connection.send_app_message)
                        finally:
                            await connection.disconnect()
                            self.calls.pop(claim.owner, None)

                task = asyncio.create_task(run())
                task.add_done_callback(self._observe)
                self.calls[claim.owner] = (call, task)
                return answer
            except BaseException:
                call.stop()
                supervisor.cancel()
                await asyncio.gather(supervisor, return_exceptions=True)
                try:
                    await call.settle(connection.send_app_message)
                finally:
                    await connection.disconnect()
                raise

    @staticmethod
    def _observe(task: asyncio.Task[None]) -> None:
        if not task.cancelled() and task.exception() is not None:
            logger.error("call_failed", error_type=type(task.exception()).__name__)

    async def drain(self) -> None:
        self.draining = True
        async with self.admission:
            calls = list(self.calls.values())
        for call, _task in calls:
            call.stop()
        if calls:
            try:
                async with asyncio.timeout(self.settings.shutdown_drain_seconds):
                    await asyncio.gather(*(task for _, task in calls), return_exceptions=True)
            except TimeoutError:
                for _, task in calls:
                    task.cancel()
                await asyncio.gather(*(task for _, task in calls), return_exceptions=True)
