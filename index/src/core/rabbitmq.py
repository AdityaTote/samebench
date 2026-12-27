import asyncio
import logging
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager

import aio_pika
from aio_pika.abc import AbstractConnection, AbstractIncomingMessage, AbstractQueue

from src.worker.schema import EVENTS, QUEUE, ROUTE, WORK

logger = logging.getLogger("index.worker")


@asynccontextmanager
async def open_ingestion_queue(
    url: str, prefetch: int
) -> AsyncGenerator[tuple[AbstractConnection, AbstractQueue]]:
    connection = await aio_pika.connect(url, timeout=5)
    try:
        channel = await connection.channel(publisher_confirms=False)
        await channel.set_qos(prefetch_count=prefetch)
        exchange = await channel.declare_exchange(WORK, aio_pika.ExchangeType.DIRECT, durable=True)
        await channel.declare_exchange(EVENTS, aio_pika.ExchangeType.TOPIC, durable=True)
        queue = await channel.declare_queue(
            QUEUE, durable=True, arguments={"x-queue-type": "quorum"}
        )
        await queue.bind(exchange, ROUTE)
        yield connection, queue
    finally:
        if not connection.is_closed:
            try:
                async with asyncio.timeout(5):
                    await connection.close()
            except Exception:
                logger.warning("Broker close did not complete")


@asynccontextmanager
async def consume_deliveries(
    queue: AbstractQueue, handle: Callable[[AbstractIncomingMessage], Awaitable[None]]
) -> AsyncGenerator[None]:
    consumer = await queue.consume(handle)
    try:
        yield
    finally:
        if not queue.channel.is_closed:
            try:
                await queue.cancel(consumer, timeout=3)
            except Exception:
                logger.warning("Broker did not confirm consumer cancellation")
