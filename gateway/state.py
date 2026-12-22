"""Persistence ports shared by Web and independently deployed Workers."""

from __future__ import annotations

from typing import Any, Protocol

from core.learning import ExerciseState, LearningContext, LearningProgress
from gateway.contracts import GatewayEvent, GatewayEventType, TurnRecord, TurnStatus


class TurnExecutionState(Protocol):
    """Worker-facing state port; MSSQL can replace SQLite behind this interface."""

    def update_turn(
        self,
        turn_id: str,
        status: TurnStatus,
        *,
        final_text: str | None = None,
        error_kind: str | None = None,
        error_message: str | None = None,
        exercise_state: ExerciseState | None = None,
        expected_claim_generation: int | None = None,
        reply_route: str | None = None,
    ) -> TurnRecord: ...

    def get_turn(self, turn_id: str) -> TurnRecord | None: ...

    def recent_completed_turns(
        self, session_id: str, *, user_id: str, workspace_id: str, limit: int = 3,
    ) -> list[TurnRecord]: ...

    def set_turn_learning_state(
        self,
        turn_id: str,
        *,
        learning_context: LearningContext | None,
        learning_progress: LearningProgress | None,
        exercise_state: ExerciseState | None,
        guided_session_id: str | None = None,
        guided_blueprint_id: str | None = None,
        guided_blueprint_snapshot_sha256: str | None = None,
        guided_session_attempts: int = 0,
        guided_session_status: str = "active",
        expected_claim_generation: int | None = None,
    ) -> bool: ...

    def append_event(
        self,
        *,
        turn_id: str,
        session_id: str,
        event_type: GatewayEventType,
        payload: dict[str, Any] | None = None,
        expected_claim_generation: int | None = None,
    ) -> GatewayEvent: ...

    def ensure_event(
        self,
        *,
        turn_id: str,
        session_id: str,
        event_type: GatewayEventType,
        payload: dict[str, Any] | None = None,
        expected_claim_generation: int | None = None,
    ) -> GatewayEvent: ...

    def advance_guided_session(self, guided_session_id: str, **changes: Any) -> dict[str, Any]: ...
    def update_turn_guided_status(self, turn_id: str, *, status: str) -> None: ...
    def record_exercise_question(self, exercise_session_id: str, question: str) -> dict[str, Any]: ...
    def exercise_state(self, exercise_session_id: str) -> ExerciseState: ...
    def grade_exercise_answer(self, exercise_session_id: str, **result: Any) -> ExerciseState: ...
    def close(self) -> None: ...
