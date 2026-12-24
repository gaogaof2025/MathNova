# 文件职责：定义 Web 与独立 Worker 共用的轮次状态持久化接口。
"""Persistence ports shared by Web and independently deployed Workers."""

from __future__ import annotations

from typing import Any, Protocol

from server.modules.learning.context import LearningContext, LearningProgress
from server.application.gateway.contracts import GatewayEvent, GatewayEventType, TurnRecord, TurnStatus


# 定义 Web 与独立 Worker 共用的轮次状态持久化接口。
class TurnExecutionState(Protocol):
    """Worker-facing state port; MSSQL can replace SQLite behind this interface."""

    # 更新轮次状态、回答和错误信息。
    def update_turn(
        self,
        turn_id: str,
        status: TurnStatus,
        *,
        final_text: str | None = None,
        error_kind: str | None = None,
        error_message: str | None = None,
        expected_claim_generation: int | None = None,
        reply_route: str | None = None,
    ) -> TurnRecord: ...

    # 读取轮次。
    def get_turn(self, turn_id: str) -> TurnRecord | None: ...

    # 查询近期已完成轮次。
    def recent_completed_turns(
        self, session_id: str, *, user_id: str, workspace_id: str, limit: int = 3,
    ) -> list[TurnRecord]: ...

    # 设置轮次学习快照。
    def set_turn_learning_state(
        self,
        turn_id: str,
        *,
        learning_context: LearningContext | None,
        learning_progress: LearningProgress | None,
        guided_session_id: str | None = None,
        guided_blueprint_id: str | None = None,
        guided_blueprint_snapshot_sha256: str | None = None,
        guided_session_attempts: int = 0,
        guided_session_status: str = "active",
        expected_claim_generation: int | None = None,
    ) -> bool: ...

    # 分配序号并持久化事件。
    def append_event(
        self,
        *,
        turn_id: str,
        session_id: str,
        event_type: GatewayEventType,
        payload: dict[str, Any] | None = None,
        expected_claim_generation: int | None = None,
    ) -> GatewayEvent: ...

    # 确保事件存在，支持幂等恢复。
    def ensure_event(
        self,
        *,
        turn_id: str,
        session_id: str,
        event_type: GatewayEventType,
        payload: dict[str, Any] | None = None,
        expected_claim_generation: int | None = None,
    ) -> GatewayEvent: ...

    # 推进引导教学会话。
    def advance_guided_session(self, guided_session_id: str, **changes: Any) -> dict[str, Any]: ...
    # 更新轮次引导状态。
    def update_turn_guided_status(self, turn_id: str, *, status: str) -> None: ...
    # 关闭组件并释放资源。
    def close(self) -> None: ...
