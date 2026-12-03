"""RabbitMQ 拓扑声明与可靠发布抽象（开启 Publisher Confirms 与死信队列 DLQ）"""

from __future__ import annotations

import json
from typing import Any, Optional, Protocol

import aio_pika
from aio_pika import DeliveryMode, ExchangeType, Message

from app.config import config

EVENTS_EXCHANGE = "oncall.events"
DLX_EXCHANGE = "oncall.dlx"
NOTIFICATIONS_QUEUE = "oncall.notifications"
NOTIFICATIONS_DLQ = "oncall.notifications.dlq"
DIAGNOSIS_QUEUE = "oncall.diagnosis"


class EventPublisher(Protocol):
    """事件发布接口协议（便于生产使用 RabbitMQ、单测注入内存实现）。"""

    async def publish(
        self,
        routing_key: str,
        body: dict[str, Any],
        *,
        message_id: Optional[str] = None,
    ) -> None: ...

    async def publish_dlq(
        self,
        routing_key: str,
        body: dict[str, Any],
        *,
        reason: str,
        message_id: Optional[str] = None,
    ) -> None: ...


class RabbitMQBroker:
    """基于 aio-pika 的 RabbitMQ 客户端（支持 Publisher Confirms 与 DLQ）。"""

    def __init__(self, url: Optional[str] = None):
        self.url = url or config.rabbitmq_url
        self._connection: Optional[aio_pika.abc.AbstractRobustConnection] = None
        self._channel: Optional[aio_pika.abc.AbstractChannel] = None
        self._events_exchange: Optional[aio_pika.abc.AbstractExchange] = None
        self._dlx_exchange: Optional[aio_pika.abc.AbstractExchange] = None

    async def connect(self) -> None:
        if self._connection is not None and not self._connection.is_closed:
            return
        self._connection = await aio_pika.connect_robust(self.url)
        # 开启 publisher_confirms 保证 broker 持久化确认
        self._channel = await self._connection.channel(publisher_confirms=True)
        await self._channel.set_qos(prefetch_count=10)

        self._events_exchange = await self._channel.declare_exchange(
            EVENTS_EXCHANGE, ExchangeType.TOPIC, durable=True
        )
        self._dlx_exchange = await self._channel.declare_exchange(
            DLX_EXCHANGE, ExchangeType.TOPIC, durable=True
        )

        # 声明通知死信队列与主队列
        dlq = await self._channel.declare_queue(NOTIFICATIONS_DLQ, durable=True)
        await dlq.bind(self._dlx_exchange, routing_key="notifications.dlq.#")

        notif_queue = await self._channel.declare_queue(
            NOTIFICATIONS_QUEUE,
            durable=True,
            arguments={
                "x-dead-letter-exchange": DLX_EXCHANGE,
                "x-dead-letter-routing-key": "notifications.dlq.dead",
            },
        )
        await notif_queue.bind(self._events_exchange, routing_key="incident.#")
        await notif_queue.bind(self._events_exchange, routing_key="diagnosis.report.#")

        diag_queue = await self._channel.declare_queue(DIAGNOSIS_QUEUE, durable=True)
        await diag_queue.bind(self._events_exchange, routing_key="incident.firing")

    async def publish(
        self,
        routing_key: str,
        body: dict[str, Any],
        *,
        message_id: Optional[str] = None,
    ) -> None:
        await self.connect()
        assert self._events_exchange is not None
        msg = Message(
            body=json.dumps(body, ensure_ascii=False).encode("utf-8"),
            content_type="application/json",
            delivery_mode=DeliveryMode.PERSISTENT,
            message_id=message_id,
        )
        await self._events_exchange.publish(msg, routing_key=routing_key, mandatory=False)

    async def publish_dlq(
        self,
        routing_key: str,
        body: dict[str, Any],
        *,
        reason: str,
        message_id: Optional[str] = None,
    ) -> None:
        await self.connect()
        assert self._dlx_exchange is not None
        wrapped = {"reason": reason, "original_event": body}
        msg = Message(
            body=json.dumps(wrapped, ensure_ascii=False).encode("utf-8"),
            content_type="application/json",
            delivery_mode=DeliveryMode.PERSISTENT,
            message_id=message_id,
        )
        await self._dlx_exchange.publish(msg, routing_key=f"notifications.dlq.{routing_key}")

    async def close(self) -> None:
        if self._connection is not None and not self._connection.is_closed:
            await self._connection.close()
        self._connection = None
        self._channel = None
        self._events_exchange = None
        self._dlx_exchange = None
