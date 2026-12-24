# 文件职责：通过异步队列分发持久化网关事件，支持订阅和中断。

from __future__ import annotations

import asyncio
from dataclasses import dataclass

from server.application.gateway.contracts import GatewayEvent


class GatewayEventStreamInterrupted(RuntimeError):
    """Live transport was interrupted; consumers must replay durable events."""


_INTERRUPTED = object()


@dataclass(slots=True)
class _Subscription:
    queue: asyncio.Queue[GatewayEvent | object]
    turn_id: str | None
    session_id: str | None


# 通过异步队列分发持久化网关事件，支持订阅和中断。
class GatewayEventSubscription:
    """An authenticated live subscription whose ownership stays in the Gateway."""

    # 初始化依赖与内部状态。
    def __init__(
        self,
        broker: "GatewayEventBroker",
        subscription_id: int,
        queue: asyncio.Queue[GatewayEvent | object],
    ) -> None:
        self._broker = broker
        self._subscription_id = subscription_id
        self._queue = queue
        self._closed = False

    # 返回异步迭代器。
    def __aiter__(self) -> "GatewayEventSubscription":
        return self

    # 等待下一条订阅事件。
    async def __anext__(self) -> GatewayEvent:
        if self._closed:
            raise StopAsyncIteration
        event = await self._queue.get()
        if event is _INTERRUPTED:
            raise GatewayEventStreamInterrupted(
                "live event transport interrupted; replay durable events"
            )
        return event

    # 关闭组件并释放资源。
    async def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._broker.unsubscribe(self._subscription_id)


# 通过异步队列分发持久化网关事件，支持订阅和中断。
class GatewayEventBroker:
    # 初始化依赖与内部状态。
    def __init__(self) -> None:
        self._subscriptions: dict[int, _Subscription] = {}
        self._next_id = 1

    # 注册实时事件订阅。
    def subscribe(
        self,
        *,
        turn_id: str | None = None,
        session_id: str | None = None,
        maxsize: int = 500,
    ) -> tuple[int, asyncio.Queue[GatewayEvent | object]]:
        if turn_id is None and session_id is None:
            raise ValueError("turn_id or session_id is required")
        queue: asyncio.Queue[GatewayEvent | object] = asyncio.Queue(maxsize=maxsize)
        subscription_id = self._next_id
        self._next_id += 1
        self._subscriptions[subscription_id] = _Subscription(queue, turn_id, session_id)
        return subscription_id, queue

    # 注销订阅并释放资源。
    def unsubscribe(self, subscription_id: int) -> None:
        self._subscriptions.pop(subscription_id, None)

    # 创建异步事件订阅对象。
    def open_subscription(
        self,
        *,
        turn_id: str | None = None,
        session_id: str | None = None,
        maxsize: int = 500,
    ) -> GatewayEventSubscription:
        subscription_id, queue = self.subscribe(
            turn_id=turn_id,
            session_id=session_id,
            maxsize=maxsize,
        )
        return GatewayEventSubscription(self, subscription_id, queue)

    # 向匹配的订阅队列分发事件。
    def publish(self, event: GatewayEvent) -> int:
        dropped = 0
        for subscription in tuple(self._subscriptions.values()):
            if subscription.turn_id is not None and subscription.turn_id != event.turn_id:
                continue
            if subscription.session_id is not None and subscription.session_id != event.session_id:
                continue
            try:
                subscription.queue.put_nowait(event)
            except asyncio.QueueFull:
                # Keep the newest event (especially terminal state). Consumers
                # detect the sequence gap and recover the dropped rows from SQLite.
                try:
                    subscription.queue.get_nowait()
                    subscription.queue.put_nowait(event)
                except (asyncio.QueueEmpty, asyncio.QueueFull):
                    pass
                dropped += 1
        return dropped

    # 通知所有订阅者事件流中断。
    def interrupt_all(self) -> int:
        """Wake live subscribers so network adapters force a durable replay."""
        interrupted = 0
        for subscription in tuple(self._subscriptions.values()):
            try:
                subscription.queue.put_nowait(_INTERRUPTED)
            except asyncio.QueueFull:
                try:
                    subscription.queue.get_nowait()
                    subscription.queue.put_nowait(_INTERRUPTED)
                except (asyncio.QueueEmpty, asyncio.QueueFull):
                    continue
            interrupted += 1
        return interrupted

    @property
    def subscriber_count(self) -> int:
        return len(self._subscriptions)
