"""RabbitMQ manual-ACK consumers for Recall completion and task queues."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable

import structlog
from aio_pika.abc import AbstractIncomingMessage, AbstractQueue, AbstractRobustChannel

logger = structlog.get_logger(__name__)

DeliveryCallback = Callable[[bytes, str | None, str | None], Awaitable[str]]


class QueueConsumer:
    """Consumes one queue with explicit manual ACK and graceful in-flight draining."""

    def __init__(
        self,
        *,
        name: str,
        channel: AbstractRobustChannel,
        queue: AbstractQueue,
        handler: DeliveryCallback,
    ) -> None:
        self._name = name
        self._channel = channel
        self._queue = queue
        self._handler = handler
        self._consumer_tag: str | None = None
        self._inflight: set[asyncio.Task[None]] = set()
        self._draining = False

    async def start(self) -> None:
        self._consumer_tag = await self._queue.consume(self._on_message, no_ack=False)

    def _on_message(self, message: AbstractIncomingMessage) -> asyncio.Task[None]:
        task = asyncio.create_task(self._process(message))
        self._inflight.add(task)
        task.add_done_callback(self._inflight.discard)
        return task

    async def _process(self, message: AbstractIncomingMessage) -> None:
        if self._draining:
            await message.nack(requeue=True)
            return
        try:
            await self._handler(message.body, message.message_id, message.correlation_id)
        except asyncio.CancelledError:
            # Do not ACK an interrupted delivery; let the broker redeliver on channel close.
            raise
        except Exception as exc:
            logger.warning(
                "consumer_delivery_unhandled_error",
                consumer=self._name,
                error=type(exc).__name__,
            )
            await message.nack(requeue=True)
            return
        await message.ack()

    async def stop(self, *, drain_timeout_seconds: float) -> None:
        self._draining = True
        if self._consumer_tag is not None:
            try:
                await self._queue.cancel(self._consumer_tag)
            except Exception as exc:
                logger.warning(
                    "consumer_cancel_failed",
                    consumer=self._name,
                    error=type(exc).__name__,
                )
            self._consumer_tag = None

        if self._inflight:
            done, pending = await asyncio.wait(
                set(self._inflight),
                timeout=drain_timeout_seconds,
            )
            del done
            for task in pending:
                task.cancel()
            if pending:
                await asyncio.gather(*pending, return_exceptions=True)

        if not self._channel.is_closed:
            await self._channel.close()
