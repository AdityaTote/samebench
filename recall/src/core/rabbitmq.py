"""RabbitMQ topology, publisher confirms, and robust connection management."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

import aio_pika
from aio_pika import DeliveryMode, ExchangeType, Message
from aio_pika.abc import (
    AbstractExchange,
    AbstractQueue,
    AbstractRobustChannel,
    AbstractRobustConnection,
)
from aio_pika.exceptions import AMQPError, DeliveryError

from src.config import Settings
from src.worker.error import BrokerUnavailableError, UnroutableMessageError


class RabbitMQClient:
    """Owns one robust RabbitMQ connection, declared Recall topology, and confirmed publishing."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._connection: AbstractRobustConnection | None = None
        self._publish_channel: AbstractRobustChannel | None = None
        self._work_exchange: AbstractExchange | None = None
        self._events_exchange: AbstractExchange | None = None
        self._lock = asyncio.Lock()

    @property
    def is_connected(self) -> bool:
        return (
            self._connection is not None
            and not self._connection.is_closed
            and self._publish_channel is not None
            and not self._publish_channel.is_closed
        )

    async def connect(self) -> AbstractRobustConnection:
        async with self._lock:
            if self.is_connected and self._connection is not None:
                return self._connection
            try:
                conn = await aio_pika.connect_robust(self._settings.rabbitmq_uri, timeout=10)
                pub_ch = await conn.channel(publisher_confirms=True)
                work_ex, events_ex = await self._declare_topology(pub_ch)
            except Exception as exc:
                raise BrokerUnavailableError(
                    "Failed to connect or declare RabbitMQ topology"
                ) from exc
            self._connection = conn
            self._publish_channel = pub_ch
            self._work_exchange = work_ex
            self._events_exchange = events_ex
            return conn

    async def _declare_topology(
        self, channel: AbstractRobustChannel
    ) -> tuple[AbstractExchange, AbstractExchange]:
        work_ex = await channel.declare_exchange(
            self._settings.rabbitmq_work_exchange,
            ExchangeType.DIRECT,
            durable=True,
        )
        events_ex = await channel.declare_exchange(
            self._settings.rabbitmq_events_exchange,
            ExchangeType.TOPIC,
            durable=True,
        )
        completion_q = await channel.declare_queue(
            self._settings.rabbitmq_completion_queue,
            durable=True,
            arguments={"x-queue-type": "quorum"},
        )
        await completion_q.bind(
            events_ex,
            routing_key=self._settings.rabbitmq_completion_routing_key,
        )

        work_q = await channel.declare_queue(
            self._settings.rabbitmq_work_queue,
            durable=True,
            arguments={"x-queue-type": "quorum"},
        )
        await work_q.bind(work_ex, routing_key=self._settings.rabbitmq_work_routing_key)
        return work_ex, events_ex

    async def open_consumer_queue(
        self,
        *,
        queue_name: str,
        prefetch_count: int,
    ) -> tuple[AbstractRobustChannel, AbstractQueue]:
        conn = await self.connect()
        channel = await conn.channel()
        await channel.set_qos(prefetch_count=prefetch_count)
        await self._declare_topology(channel)
        queue = await channel.get_queue(queue_name, ensure=True)
        return channel, queue

    async def publish_confirmed(
        self,
        *,
        exchange_name: str,
        routing_key: str,
        message_id: str,
        correlation_id: str,
        body: bytes,
        mandatory: bool,
    ) -> None:
        async with self._lock:
            if not self.is_connected:
                raise BrokerUnavailableError("RabbitMQ publish channel is not connected")
            exchange = (
                self._work_exchange
                if exchange_name == self._settings.rabbitmq_work_exchange
                else self._events_exchange
            )
            if exchange is None:
                raise BrokerUnavailableError(f"Exchange {exchange_name} is not declared")
            message = Message(
                body=body,
                content_type="application/json",
                delivery_mode=DeliveryMode.PERSISTENT,
                message_id=message_id,
                correlation_id=correlation_id,
                timestamp=datetime.now(UTC),
            )
            try:
                await exchange.publish(message, routing_key=routing_key, mandatory=mandatory)
            except DeliveryError as exc:
                raise UnroutableMessageError(f"Message unroutable for {routing_key}") from exc
            except AMQPError as exc:
                raise BrokerUnavailableError("Broker publish failed") from exc

    async def close(self) -> None:
        async with self._lock:
            if self._publish_channel is not None and not self._publish_channel.is_closed:
                await self._publish_channel.close()
            if self._connection is not None and not self._connection.is_closed:
                await self._connection.close()
            self._publish_channel = None
            self._connection = None
            self._work_exchange = None
            self._events_exchange = None
