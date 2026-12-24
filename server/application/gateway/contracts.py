# 文件职责：定义轮次请求、状态、事件、评测追踪标识及异常，供接口和执行层共享。
"""Versioned framework-neutral contracts for the Backend Gateway Core."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, computed_field, model_validator

from server.modules.learning.context import LearningContext, LearningProgress


# 返回当前 UTC 时间。
def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class TurnStatus(str, Enum):
    ACCEPTED = "accepted"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    INTERRUPTED = "interrupted"


# 定义可由接口层识别并处理的特定异常。
class TurnClaimMismatchError(RuntimeError):
    """A stale Worker attempted to mutate a Turn owned by another generation."""


class GatewayEventType(str, Enum):
    TURN_ACCEPTED = "turn.accepted"
    TURN_STARTED = "turn.started"
    TURN_HANDOVER = "turn.handover"
    TURN_COMPLETED = "turn.completed"
    TURN_FAILED = "turn.failed"
    TURN_CANCELLED = "turn.cancelled"
    MESSAGE_DELTA = "message.delta"
    MESSAGE_COMPLETED = "message.completed"
    MESSAGE_INJECTED = "message.injected"
    TOOL_STARTED = "tool.started"
    TOOL_COMPLETED = "tool.completed"
    TOOL_FAILED = "tool.failed"
    WORKER_UPDATE = "worker.update"
    GAP = "stream.gap"


class EvaluationContext(BaseModel):
    """Identifies a case within one evaluation batch for observability."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    run_id: str = Field(min_length=1, max_length=128)
    suite_id: str = Field(min_length=1, max_length=128)
    case_id: str = Field(min_length=1, max_length=256)

    # 转换评测追踪属性。
    def trace_attributes(self) -> dict[str, str]:
        return {
            "evaluation_run_id": self.run_id,
            "evaluation_suite_id": self.suite_id,
            "evaluation_case_id": self.case_id,
        }


class SubmitTurnRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_id: str
    content: str = Field(default="", max_length=200_000)
    attachments: list[dict[str, str]] = Field(default_factory=list)
    idempotency_key: str | None = Field(default=None, max_length=128)
    learning_context: LearningContext | None = None
    evaluation: EvaluationContext | None = None
    model_profile: str | None = Field(
        default=None, pattern=r"^[a-z][a-z0-9_-]{0,63}$"
    )
    thinking_enabled: bool = True

    # 校验正文或附件至少存在一个。
    @model_validator(mode="after")
    def require_content_or_attachment(self) -> "SubmitTurnRequest":
        if not self.content.strip() and not self.attachments:
            raise ValueError("content 或 attachments 至少提供一项")
        return self


class InjectMessageRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_id: str
    content: str = Field(min_length=1, max_length=200_000)


class TurnAccepted(BaseModel):
    model_config = ConfigDict(frozen=True)

    turn_id: str
    session_id: str
    status: TurnStatus
    duplicate: bool = False


class GuidedSessionRef(BaseModel):
    """Immutable guided-session evidence attached to the turn that used it."""

    model_config = ConfigDict(frozen=True)

    id: str
    blueprint_id: str | None = None
    blueprint_snapshot_sha256: str | None = None
    attempts: int = Field(default=0, ge=0)
    status: str = "active"


class TurnRecord(BaseModel):
    model_config = ConfigDict(frozen=True)

    turn_id: str
    session_id: str
    workspace_id: str
    user_id: str
    status: TurnStatus
    input_text: str
    reply_route: str | None = Field(default=None, exclude=True)
    learning_context: LearningContext | None = None
    learning_progress: LearningProgress | None = None
    guided_session: GuidedSessionRef | None = None
    final_text: str | None = None
    error_kind: str | None = None
    error_message: str | None = None
    created_at: datetime = Field(default_factory=utc_now)
    started_at: datetime | None = None
    completed_at: datetime | None = None

    # 判断轮次能否纳入学习报表。
    @computed_field
    @property
    def learning_report_eligible(self) -> bool:
        return self.reply_route in (None, "study")


class GatewayEvent(BaseModel):
    model_config = ConfigDict(frozen=True)

    event_id: str
    turn_id: str
    session_id: str
    sequence: int = Field(ge=1)
    type: GatewayEventType
    created_at: datetime = Field(default_factory=utc_now)
    payload: dict[str, Any] = Field(default_factory=dict)


class GatewayHealth(BaseModel):
    model_config = ConfigDict(frozen=True)

    status: str
    started: bool
    accepting_turns: bool
    active_turns: int
    subscribers: int
    database: str
    durable_events: int


# 定义可由接口层识别并处理的特定异常。
class GatewayNotStartedError(RuntimeError):
    pass


# 定义可由接口层识别并处理的特定异常。
class TurnConflictError(RuntimeError):
    pass


# 定义可由接口层识别并处理的特定异常。
class EmotionalSafetyNotice(TurnConflictError):
    """Fixed safety guidance for input received while another turn is running."""




# 定义可由接口层识别并处理的特定异常。
class ResourceNotFoundError(LookupError):
    pass




# 定义可由接口层识别并处理的特定异常。
class TeachingConfigurationError(ValueError):
    """Teacher catalogue cannot safely serve the learner's current selection."""

    pass
