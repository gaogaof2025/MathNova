# 文件职责：提供 SQLite 历史仓储实现，负责轮次及可回放事件持久化，正常运行使用 MySQL。
"""SQLite WAL persistence for Gateway turns, replayable events, and outbox."""

from __future__ import annotations

import json
import random
import hashlib
import re
import sqlite3
import threading
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import unquote

from server.application.gateway.contracts import (
    GatewayEvent,
    GatewayEventType,
    TeachingConfigurationError,
    GuidedSessionRef,
    TurnRecord,
    TurnStatus,
)
from server.modules.learning.context import LearningContext, LearningProgress, knowledge_point_ids, read_learning_context
from server.application.gateway.analytics_time import localize_turn_time


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


# 提供 SQLite 历史仓储实现，负责轮次及可回放事件持久化，正常运行使用 MySQL。
class GatewayRepository:
    # 初始化依赖与内部状态。
    def __init__(self, path: str | Path, *, knowledge_point_prompt_budget: int = 12_000) -> None:
        self.path = Path(path)
        self.knowledge_point_prompt_budget = max(1, knowledge_point_prompt_budget)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(self.path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._initialize()

    # 初始化数据库表及索引。
    def _initialize(self) -> None:
        with self._lock, self._conn:
            self._conn.executescript(
                """
                PRAGMA journal_mode=WAL;
                PRAGMA synchronous=NORMAL;
                PRAGMA busy_timeout=5000;
                PRAGMA foreign_keys=ON;
                CREATE TABLE IF NOT EXISTS gateway_turns (
                    turn_id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL,
                    workspace_id TEXT NOT NULL,
                    user_id TEXT NOT NULL,
                    status TEXT NOT NULL,
                    input_text TEXT NOT NULL,
                    reply_route TEXT,
                    learning_context_json TEXT,
                    learning_progress_json TEXT,
                    guided_session_id TEXT,
                    guided_blueprint_id TEXT,
                    guided_blueprint_snapshot_sha256 TEXT,
                    guided_session_attempts INTEGER,
                    guided_session_status TEXT,
                    exercise_state_json TEXT,
                    final_text TEXT,
                    error_kind TEXT,
                    error_message TEXT,
                    idempotency_key TEXT,
                    created_at TEXT NOT NULL,
                    started_at TEXT,
                    completed_at TEXT,
                    UNIQUE(user_id, session_id, idempotency_key)
                );
                CREATE INDEX IF NOT EXISTS idx_gateway_turns_session
                    ON gateway_turns(session_id, created_at DESC);
                CREATE INDEX IF NOT EXISTS idx_gateway_turns_status
                    ON gateway_turns(status, created_at);
                CREATE TABLE IF NOT EXISTS gateway_events (
                    event_id TEXT PRIMARY KEY,
                    turn_id TEXT NOT NULL,
                    session_id TEXT NOT NULL,
                    sequence INTEGER NOT NULL,
                    event_type TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    UNIQUE(turn_id, sequence),
                    FOREIGN KEY(turn_id) REFERENCES gateway_turns(turn_id) ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS idx_gateway_events_session
                    ON gateway_events(session_id, created_at);
                CREATE TABLE IF NOT EXISTS gateway_user_settings (
                    user_id TEXT PRIMARY KEY,
                    revision INTEGER NOT NULL DEFAULT 0,
                    settings_json TEXT NOT NULL DEFAULT '{}',
                    updated_at TEXT NOT NULL
                );
                -- Teaching assets are deliberately independent from chat sessions,
                -- turns, and user UI settings.  Editing a course cannot mutate a
                -- learner transcript or LangGraph checkpoint.
                CREATE TABLE IF NOT EXISTS gateway_teaching_catalogs (
                    workspace_id TEXT PRIMARY KEY,
                    revision INTEGER NOT NULL DEFAULT 0,
                    catalog_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS gateway_blueprints (
                    workspace_id TEXT NOT NULL, blueprint_id TEXT NOT NULL, kind TEXT NOT NULL,
                    topic_id TEXT NOT NULL, knowledge_point_id TEXT NOT NULL, level TEXT,
                    status TEXT NOT NULL, blueprint_json TEXT NOT NULL, updated_at TEXT NOT NULL,
                    PRIMARY KEY(workspace_id, blueprint_id)
                );
                CREATE INDEX IF NOT EXISTS idx_gateway_blueprints_assignment
                    ON gateway_blueprints(workspace_id, kind, topic_id, knowledge_point_id, level, status);
                CREATE TABLE IF NOT EXISTS gateway_exercise_sessions (
                    id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL,
                    workspace_id TEXT NOT NULL,
                    user_id TEXT NOT NULL,
                    topic_id TEXT NOT NULL,
                    mode TEXT NOT NULL,
                    status TEXT NOT NULL,
                    blueprint_snapshot_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_gateway_exercise_sessions_chat
                    ON gateway_exercise_sessions(session_id, topic_id, mode, status);
                CREATE TABLE IF NOT EXISTS gateway_exercise_questions (
                    id TEXT PRIMARY KEY,
                    exercise_session_id TEXT NOT NULL,
                    sequence INTEGER NOT NULL,
                    question TEXT NOT NULL,
                    rubric_json TEXT NOT NULL,
                    status TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    completed_at TEXT,
                    UNIQUE(exercise_session_id, sequence)
                );
                CREATE TABLE IF NOT EXISTS gateway_exercise_attempts (
                    id TEXT PRIMARY KEY,
                    exercise_question_id TEXT NOT NULL,
                    answer TEXT NOT NULL,
                    attempt_number INTEGER NOT NULL,
                    rubric_matches_json TEXT NOT NULL,
                    normalized_score INTEGER NOT NULL,
                    passed INTEGER NOT NULL,
                    feedback TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS gateway_learning_evidence (
                    id TEXT PRIMARY KEY,
                    exercise_session_id TEXT NOT NULL,
                    exercise_question_id TEXT NOT NULL,
                    blueprint_snapshot_json TEXT NOT NULL,
                    question TEXT NOT NULL,
                    learner_answer TEXT NOT NULL,
                    attempt_number INTEGER NOT NULL,
                    rubric_matches_json TEXT NOT NULL,
                    normalized_score INTEGER NOT NULL,
                    passed INTEGER NOT NULL,
                    knowledge_point_ids_json TEXT NOT NULL,
                    completed_at TEXT NOT NULL,
                    UNIQUE(exercise_question_id, attempt_number)
                );
                CREATE TABLE IF NOT EXISTS gateway_guided_sessions (
                    id TEXT PRIMARY KEY, session_id TEXT NOT NULL, workspace_id TEXT NOT NULL,
                    user_id TEXT NOT NULL, topic_id TEXT NOT NULL, status TEXT NOT NULL,
                    objective TEXT NOT NULL, stage TEXT NOT NULL, learner_responses_json TEXT NOT NULL,
                    known_concepts_json TEXT NOT NULL, misconceptions_json TEXT NOT NULL,
                    last_question TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0,
                    guided_blueprint_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL, updated_at TEXT NOT NULL, completed_at TEXT
                );
                CREATE UNIQUE INDEX IF NOT EXISTS idx_gateway_guided_sessions_active
                    ON gateway_guided_sessions(session_id, topic_id) WHERE status='active';
                DROP TABLE IF EXISTS gateway_outbox;
                """
            )
            columns = {row["name"] for row in self._conn.execute("PRAGMA table_info(gateway_turns)")}
            for name in (
                "learning_context_json", "learning_progress_json", "exercise_state_json",
                "guided_session_id", "guided_blueprint_id", "guided_blueprint_snapshot_sha256",
                "guided_session_attempts", "guided_session_status",
                "reply_route",
            ):
                if name not in columns:
                    self._conn.execute(f"ALTER TABLE gateway_turns ADD COLUMN {name} TEXT")
            exercise_columns = {row["name"] for row in self._conn.execute("PRAGMA table_info(gateway_exercise_sessions)")}
            if "completed_at" not in exercise_columns:
                self._conn.execute("ALTER TABLE gateway_exercise_sessions ADD COLUMN completed_at TEXT")
            guided_columns = {row["name"] for row in self._conn.execute("PRAGMA table_info(gateway_guided_sessions)")}
            if "guided_blueprint_json" not in guided_columns:
                self._conn.execute("ALTER TABLE gateway_guided_sessions ADD COLUMN guided_blueprint_json TEXT NOT NULL DEFAULT '{}'")

    # 创建轮次及处理幂等请求。
    def create_turn(
        self,
        *,
        turn_id: str,
        session_id: str,
        workspace_id: str,
        user_id: str,
        input_text: str,
        idempotency_key: str | None,
        reply_route: str | None = None,
        learning_context: LearningContext | None = None,
        learning_progress: LearningProgress | None = None,
        guided_session_id: str | None = None,
        guided_blueprint_id: str | None = None,
        guided_blueprint_snapshot_sha256: str | None = None,
        guided_session_attempts: int | None = None,
        guided_session_status: str | None = None,
        dispatch_payload: str | None = None,
        # The MySQL repository performs quota admission in the same
        # transaction as turn creation.  Keep the in-memory repository
        # compatible with that gateway contract; quota-aware callers may use
        # this repository in tests and local development where admission is
        # intentionally disabled.
        quota_admission: Any = None,
        quota_role_codes: tuple[str, ...] = (),
        quota_classroom_ids: tuple[str, ...] = (),
    ) -> tuple[TurnRecord, bool]:
        with self._lock, self._conn:
            if idempotency_key:
                existing = self._conn.execute(
                    "SELECT * FROM gateway_turns WHERE user_id=? AND session_id=? "
                    "AND idempotency_key=?",
                    (user_id, session_id, idempotency_key),
                ).fetchone()
                if existing:
                    return self._turn(existing), True
            created_at = _now()
            self._conn.execute(
                """INSERT INTO gateway_turns (
                   turn_id,session_id,workspace_id,user_id,status,input_text,reply_route,
                   learning_context_json,learning_progress_json,guided_session_id,guided_blueprint_id,
                   guided_blueprint_snapshot_sha256,guided_session_attempts,guided_session_status,
                   idempotency_key,created_at
                   ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    turn_id,
                    session_id,
                    workspace_id,
                    user_id,
                    TurnStatus.ACCEPTED.value,
                    input_text,
                    reply_route,
                    learning_context.model_dump_json() if learning_context else None,
                    learning_progress.model_dump_json() if learning_progress else None,
                    guided_session_id,
                    guided_blueprint_id,
                    guided_blueprint_snapshot_sha256,
                    guided_session_attempts,
                    guided_session_status,
                    idempotency_key,
                    created_at,
                ),
            )
            row = self._conn.execute(
                "SELECT * FROM gateway_turns WHERE turn_id=?", (turn_id,)
            ).fetchone()
            return self._turn(row), False

    # 更新轮次状态、回答和错误信息。
    def update_turn(
        self,
        turn_id: str,
        status: TurnStatus,
        *,
        final_text: str | None = None,
        error_kind: str | None = None,
        error_message: str | None = None,
        dispatch_payload: str | None = None,
        reply_route: str | None = None,
    ) -> TurnRecord:
        fields: dict[str, Any] = {
            "status": status.value,
            "final_text": final_text,
            "error_kind": error_kind,
            "error_message": error_message[:1000] if error_message else None,
        }
        if status == TurnStatus.ACCEPTED:
            fields["started_at"] = None
            fields["completed_at"] = None
        if status == TurnStatus.RUNNING:
            fields["started_at"] = _now()
        if status in {
            TurnStatus.COMPLETED,
            TurnStatus.FAILED,
            TurnStatus.CANCELLED,
            TurnStatus.INTERRUPTED,
        }:
            fields["completed_at"] = _now()
        if reply_route is not None:
            fields["reply_route"] = reply_route
        assignments = ",".join(f"{key}=?" for key in fields)
        with self._lock, self._conn:
            current = self._conn.execute(
                "SELECT * FROM gateway_turns WHERE turn_id=?", (turn_id,)
            ).fetchone()
            if current is None:
                raise KeyError(turn_id)
            terminal_statuses = {
                TurnStatus.COMPLETED.value,
                TurnStatus.FAILED.value,
                TurnStatus.CANCELLED.value,
                TurnStatus.INTERRUPTED.value,
            }
            retrying_dispatch_failure = (
                current["status"] == TurnStatus.FAILED.value
                and current["error_kind"] == "dispatch_failed"
                and status == TurnStatus.ACCEPTED
            )
            if (
                current["status"] in terminal_statuses
                and current["status"] != status.value
                and not retrying_dispatch_failure
            ):
                return self._turn(current)
            self._conn.execute(
                f"UPDATE gateway_turns SET {assignments} WHERE turn_id=?",
                (*fields.values(), turn_id),
            )
            row = self._conn.execute(
                "SELECT * FROM gateway_turns WHERE turn_id=?", (turn_id,)
            ).fetchone()
            return self._turn(row)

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
    ) -> bool:
        with self._lock, self._conn:
            current = self._conn.execute(
                "SELECT status FROM gateway_turns WHERE turn_id=?", (turn_id,),
            ).fetchone()
            if current is None:
                raise KeyError(turn_id)
            if current["status"] not in (TurnStatus.ACCEPTED.value, TurnStatus.RUNNING.value):
                return False
            self._conn.execute(
                """UPDATE gateway_turns SET learning_context_json=?,learning_progress_json=?,
                   guided_session_id=?,guided_blueprint_id=?,
                   guided_blueprint_snapshot_sha256=?,guided_session_attempts=?,guided_session_status=?
                   WHERE turn_id=?""",
                (
                    learning_context.model_dump_json() if learning_context else None,
                    learning_progress.model_dump_json() if learning_progress else None,
                    guided_session_id, guided_blueprint_id, guided_blueprint_snapshot_sha256,
                    guided_session_attempts, guided_session_status, turn_id,
                ),
            )
        return True

    # 更新轮次引导状态。
    def update_turn_guided_status(self, turn_id: str, *, status: str) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                "UPDATE gateway_turns SET guided_session_status=? WHERE turn_id=?",
                (status, turn_id),
            )

    # 读取轮次。
    def get_turn(self, turn_id: str) -> TurnRecord | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM gateway_turns WHERE turn_id=?", (turn_id,)
            ).fetchone()
        return self._turn(row) if row else None

    def active_turn_for_session(
        self, session_id: str, *, exclude_turn_id: str | None = None
    ) -> TurnRecord | None:
        exclusion = " AND turn_id<>?" if exclude_turn_id else ""
        args: tuple[Any, ...] = (
            session_id,
            TurnStatus.ACCEPTED.value,
            TurnStatus.RUNNING.value,
            *((exclude_turn_id,) if exclude_turn_id else ()),
        )
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM gateway_turns WHERE session_id=? AND status IN (?,?) "
                + exclusion + " ORDER BY created_at DESC LIMIT 1",
                args,
            ).fetchone()
        return self._turn(row) if row else None

    # 分配序号并持久化事件。
    def append_event(
        self,
        *,
        turn_id: str,
        session_id: str,
        event_type: GatewayEventType,
        payload: dict[str, Any] | None = None,
    ) -> GatewayEvent:
        with self._lock, self._conn:
            sequence = int(
                self._conn.execute(
                    "SELECT COALESCE(MAX(sequence),0)+1 FROM gateway_events WHERE turn_id=?",
                    (turn_id,),
                ).fetchone()[0]
            )
            event = GatewayEvent(
                event_id=uuid.uuid4().hex,
                turn_id=turn_id,
                session_id=session_id,
                sequence=sequence,
                type=event_type,
                payload=payload or {},
            )
            self._conn.execute(
                "INSERT INTO gateway_events VALUES (?,?,?,?,?,?,?)",
                (
                    event.event_id,
                    event.turn_id,
                    event.session_id,
                    event.sequence,
                    event.type.value,
                    event.created_at.isoformat(),
                    json.dumps(event.payload, ensure_ascii=False, default=str),
                ),
            )
            return event

    # 读取指定序号之后的历史事件。
    def events_after(
        self, turn_id: str, *, after_sequence: int = 0, limit: int = 500
    ) -> list[GatewayEvent]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM gateway_events WHERE turn_id=? AND sequence>? "
                "ORDER BY sequence LIMIT ?",
                (turn_id, max(0, after_sequence), min(max(1, limit), 2000)),
            ).fetchall()
        return [self._event(row) for row in rows]

    # 确保事件存在，支持幂等恢复。
    def ensure_event(
        self,
        *,
        turn_id: str,
        session_id: str,
        event_type: GatewayEventType,
        payload: dict[str, Any] | None = None,
    ) -> GatewayEvent:
        """Return an existing event of this type or append it exactly once."""
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM gateway_events WHERE turn_id=? AND event_type=? "
                "ORDER BY sequence LIMIT 1",
                (turn_id, event_type.value),
            ).fetchone()
            if row is not None:
                return self._event(row)
            return self.append_event(
                turn_id=turn_id,
                session_id=session_id,
                event_type=event_type,
                payload=payload,
            )

    # 列出轮次列表。
    def list_turns(self, session_id: str, *, limit: int = 100) -> list[TurnRecord]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM gateway_turns WHERE session_id=? "
                "ORDER BY created_at DESC LIMIT ?",
                (session_id, min(max(1, limit), 500)),
            ).fetchall()
        return [self._turn(row) for row in rows]

    # 查询近期已完成轮次。
    def recent_completed_turns(
        self, session_id: str, *, user_id: str, workspace_id: str, limit: int = 3,
    ) -> list[TurnRecord]:
        with self._lock:
            rows = self._conn.execute(
                """SELECT * FROM gateway_turns WHERE session_id=? AND user_id=?
                   AND workspace_id=? AND status='completed'
                   ORDER BY created_at DESC,turn_id DESC LIMIT ?""",
                (session_id, user_id, workspace_id, min(max(1, limit), 500)),
            ).fetchall()
        return [self._turn(row) for row in rows]

    # 查询最新学习状态。
    def latest_learning_state(
        self, session_id: str, *, exclude_turn_id: str | None = None,
    ) -> tuple[LearningContext | None, LearningProgress | None]:
        with self._lock:
            row = self._conn.execute(
                """SELECT * FROM gateway_turns
                   WHERE session_id=? AND NOT (status=? AND COALESCE(error_kind,'')='turn_conflict')
                   AND (reply_route IS NULL OR reply_route='study')
                   AND (? IS NULL OR turn_id<>?)
                   ORDER BY created_at DESC,turn_id DESC LIMIT 1""",
                (session_id, TurnStatus.FAILED.value, exclude_turn_id, exclude_turn_id),
            ).fetchone()
        if row is None:
            return None, None
        turn = self._turn(row)
        return turn.learning_context, turn.learning_progress

    def turn_for_idempotency(
        self, *, user_id: str, session_id: str, idempotency_key: str
    ) -> TurnRecord | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM gateway_turns WHERE user_id=? AND session_id=? AND idempotency_key=?",
                (user_id, session_id, idempotency_key),
            ).fetchone()
        return self._turn(row) if row else None

    def teaching_topic(self, workspace_id: str, topic_id: str) -> dict[str, Any] | None:
        catalog = self.get_teaching_catalog(workspace_id)["catalog"]
        topic = next(
            (
                item for item in catalog.get("topics", [])
                if item.get("id") == topic_id and item.get("status", "enabled") == "enabled"
            ),
            None,
        )
        if topic is None:
            return None
        enabled_points = sorted(
            (
                point for point in topic.get("knowledge_points", [])
                if point.get("status", "enabled") == "enabled"
            ),
            key=lambda point: int(point.get("sort_order", 0)),
        )
        knowledge_points = [
            str(point.get("markdown") or point.get("name") or "")
            for point in enabled_points
        ]
        total_characters = sum(len(point) for point in knowledge_points)
        if total_characters > self.knowledge_point_prompt_budget:
            raise TeachingConfigurationError(
                f"主题“{topic.get('name', topic_id)}”的知识点内容超过提示词预算"
            )
        return {
            "id": topic.get("id"),
            "name": topic.get("name", ""),
            "description": topic.get("description", ""),
            "knowledge_points": knowledge_points,
        }


    def _guided_session(self, row: sqlite3.Row) -> dict[str, Any]:
        value = dict(row)
        for field in ("learner_responses", "known_concepts", "misconceptions"):
            value[field] = json.loads(value.pop(f"{field}_json"))
        value["guided_blueprint"] = json.loads(value.pop("guided_blueprint_json") or "{}")
        return value

    # 清理过期引导教学会话。
    def expire_guided_sessions(self, *, session_id: str, idle_minutes: int = 30) -> int:
        cutoff = (datetime.now(timezone.utc) - timedelta(minutes=idle_minutes)).isoformat()
        now = _now()
        with self._lock, self._conn:
            cursor = self._conn.execute(
                """UPDATE gateway_guided_sessions SET status='expired', completed_at=?, updated_at=?
                   WHERE session_id=? AND status='active' AND updated_at<?""",
                (now, now, session_id, cutoff),
            )
        return cursor.rowcount

    # 查询活跃引导教学会话。
    def active_guided_session(self, *, session_id: str, topic_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                """SELECT * FROM gateway_guided_sessions WHERE session_id=? AND topic_id=?
                   AND status='active' ORDER BY created_at DESC LIMIT 1""",
                (session_id, topic_id),
            ).fetchone()
        return self._guided_session(row) if row is not None else None

    # 启动或恢复引导教学会话。
    def start_or_resume_guided_session(
        self, *, session_id: str, workspace_id: str, user_id: str, topic_id: str, first_message: str,
        guided_blueprint: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        active = self.active_guided_session(session_id=session_id, topic_id=topic_id)
        if active is not None:
            responses = [*active["learner_responses"], first_message][:20]
            with self._lock, self._conn:
                self._conn.execute(
                    """UPDATE gateway_guided_sessions SET learner_responses_json=?, attempts=?,
                       stage='reasoning', updated_at=? WHERE id=?""",
                    (json.dumps(responses, ensure_ascii=False), int(active["attempts"]) + 1, _now(), active["id"]),
                )
            return self.active_guided_session(session_id=session_id, topic_id=topic_id) or active
        now = _now()
        record = {
            "id": str(uuid.uuid4()), "session_id": session_id, "workspace_id": workspace_id,
            "user_id": user_id, "topic_id": topic_id, "status": "active", "objective": first_message,
            "stage": "opening", "learner_responses": [], "known_concepts": [], "misconceptions": [],
            "last_question": "", "attempts": 0, "created_at": now, "updated_at": now, "completed_at": None,
            "guided_blueprint": guided_blueprint or {},
        }
        with self._lock, self._conn:
            self._conn.execute(
                """INSERT INTO gateway_guided_sessions(
                   id,session_id,workspace_id,user_id,topic_id,status,objective,stage,
                   learner_responses_json,known_concepts_json,misconceptions_json,last_question,
                   attempts,guided_blueprint_json,created_at,updated_at,completed_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (record["id"], session_id, workspace_id, user_id, topic_id, "active", first_message,
                 "opening", "[]", "[]", "[]", "", 0, json.dumps(record["guided_blueprint"], ensure_ascii=False), now, now, None),
            )
        return record

    # 推进引导教学会话。
    def advance_guided_session(
        self, guided_session_id: str, *, tutor_message: str, known_concepts: object = None,
        misconceptions: object = None, completed: bool = False,
    ) -> None:
        known = [str(item)[:300] for item in known_concepts if str(item).strip()][:30] if isinstance(known_concepts, list) else []
        mistakes = [str(item)[:300] for item in misconceptions if str(item).strip()][:20] if isinstance(misconceptions, list) else []
        now = _now()
        with self._lock, self._conn:
            self._conn.execute(
                """UPDATE gateway_guided_sessions SET stage=?, status=?, known_concepts_json=?,
                   misconceptions_json=?, last_question=?, updated_at=?, completed_at=?
                   WHERE id=? AND status='active'""",
                (
                    "completed" if completed else "awaiting_learner_response",
                    "completed" if completed else "active", json.dumps(known, ensure_ascii=False),
                    json.dumps(mistakes, ensure_ascii=False), tutor_message[:2_000], now,
                    now if completed else None, guided_session_id,
                ),
            )

    # 结束引导教学会话。
    def end_guided_sessions(self, *, session_id: str, status: str = "cancelled") -> int:
        if status not in {"completed", "cancelled", "expired"}:
            raise ValueError("invalid guided session terminal status")
        now = _now()
        with self._lock, self._conn:
            cursor = self._conn.execute(
                """UPDATE gateway_guided_sessions SET status=?, completed_at=?, updated_at=?
                   WHERE session_id=? AND status='active'""",
                (status, now, now, session_id),
            )
        return cursor.rowcount

    # 列出提问统计记录。
    def list_question_turns(
        self,
        *,
        workspace_id: str,
        since: str,
        timezone_name: str = "UTC",
    ) -> list[dict[str, Any]]:
        """Teacher read model: structured question rows (no question text).

        The time window is the only bound; aggregation must reflect every turn.
        """
        with self._lock:
            rows = self._conn.execute(
                """SELECT session_id,user_id,error_kind,created_at,learning_context_json
                   FROM gateway_turns WHERE workspace_id=? AND created_at>=?
                   AND (reply_route IS NULL OR reply_route='study')
                   ORDER BY created_at""",
                (workspace_id, since),
            ).fetchall()
        result: list[dict[str, Any]] = []
        for row in rows:
            context = json.loads(row["learning_context_json"]) if row["learning_context_json"] else {}
            created = str(row["created_at"])
            try:
                created_at = datetime.fromisoformat(created.replace("Z", "+00:00"))
            except ValueError:
                created_at = None
            if created_at is None:
                day, hour, weekday = created[:10], None, None
            else:
                day, hour, weekday = localize_turn_time(created_at, timezone_name)
            result.append(
                {
                    "session_id": row["session_id"],
                    "user_id": row["user_id"],
                    "display_name": None,
                    "username": None,
                    "role_codes": [],
                    "has_error": bool(row["error_kind"]),
                    "topic_id": context.get("topic_id"),
                    "level": context.get("level"),
                    "mode": context.get("mode"),
                    "day": day,
                    "hour": hour,
                    "weekday": weekday,
                }
            )
        return result

    # 列出学生用户标识。
    def list_student_user_ids(self) -> set[str]:
        """Return local learner ids; SQLite has no separate RBAC catalog."""
        with self._lock:
            rows = self._conn.execute(
                """SELECT user_id FROM gateway_turns
                   UNION SELECT user_id FROM gateway_exercise_sessions
                   UNION SELECT user_id FROM gateway_guided_sessions"""
            ).fetchall()
        return {str(row[0]) for row in rows if row[0]}



    def guided_session_stats(
        self,
        *,
        workspace_id: str,
        since: str,
        limit: int = 10_000,
    ) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                """SELECT user_id,topic_id,misconceptions_json FROM gateway_guided_sessions
                   WHERE workspace_id=? AND (completed_at>=? OR completed_at IS NULL)
                   ORDER BY created_at DESC LIMIT ?""",
                (workspace_id, since, min(max(1, limit), 10_000)),
            ).fetchall()
        result: list[dict[str, Any]] = []
        for row in rows:
            misconceptions = json.loads(row["misconceptions_json"] or "[]") if row["misconceptions_json"] else []
            result.append(
                {
                    "user_id": row["user_id"],
                    "topic_id": row["topic_id"],
                    "misconception_count": len(misconceptions) if isinstance(misconceptions, list) else 0,
                }
            )
        return result

    # 查询最新事件序号。
    def latest_event_sequence(self, turn_id: str) -> int:
        with self._lock:
            row = self._conn.execute(
                "SELECT COALESCE(MAX(sequence), 0) FROM gateway_events WHERE turn_id=?",
                (turn_id,),
            ).fetchone()
        return int(row[0])

    # 读取用户设置。
    def get_user_settings(self, user_id: str) -> dict[str, Any]:
        with self._lock:
            row = self._conn.execute(
                "SELECT revision,settings_json,updated_at FROM gateway_user_settings "
                "WHERE user_id=?",
                (user_id,),
            ).fetchone()
        if row is None:
            return {"revision": 0, "settings": {}, "updated_at": None}
        return {
            "revision": int(row["revision"]),
            "settings": {k:v for k,v in json.loads(row["settings_json"] or "{}").items() if k == "default_workspace_id"},
            "updated_at": row["updated_at"],
        }

    # 更新用户设置。
    def update_user_settings(
        self,
        user_id: str,
        changes: dict[str, Any],
    ) -> dict[str, Any]:
        with self._lock, self._conn:
            current = self.get_user_settings(user_id)
            merged = {**current["settings"], **{k:v for k,v in changes.items() if k == "default_workspace_id"}}
            revision = int(current["revision"]) + 1
            updated_at = _now()
            self._conn.execute(
                """INSERT INTO gateway_user_settings(user_id,revision,settings_json,updated_at)
                   VALUES (?,?,?,?)
                   ON CONFLICT(user_id) DO UPDATE SET
                     revision=excluded.revision,
                     settings_json=excluded.settings_json,
                     updated_at=excluded.updated_at""",
                (
                    user_id,
                    revision,
                    json.dumps(merged, ensure_ascii=False, separators=(",", ":")),
                    updated_at,
                ),
            )
        return {"revision": revision, "settings": merged, "updated_at": updated_at}

    # 读取教学目录。
    def get_teaching_catalog(self, workspace_id: str) -> dict[str, Any]:
        with self._lock:
            row = self._conn.execute(
                "SELECT revision,catalog_json,updated_at FROM gateway_teaching_catalogs WHERE workspace_id=?",
                (workspace_id,),
            ).fetchone()
        if row is None:
            return {"revision": 0, "catalog": {"workspace_id": workspace_id, "topics": [], "guided_blueprints": []}, "updated_at": None}
        return {"revision": int(row["revision"]), "catalog": {key: value for key, value in json.loads(row["catalog_json"]).items() if key not in {"exercise_blueprints", "review_blueprints"}}, "updated_at": row["updated_at"]}

    # 更新教学目录。
    def update_teaching_catalog(self, workspace_id: str, catalog: dict[str, Any]) -> dict[str, Any]:
        with self._lock, self._conn:
            current = self.get_teaching_catalog(workspace_id)
            revision = int(current["revision"]) + 1
            updated_at = _now()
            self._conn.execute(
                """INSERT INTO gateway_teaching_catalogs(workspace_id,revision,catalog_json,updated_at)
                   VALUES (?,?,?,?) ON CONFLICT(workspace_id) DO UPDATE SET
                   revision=excluded.revision,catalog_json=excluded.catalog_json,updated_at=excluded.updated_at""",
                (workspace_id, revision, json.dumps(catalog, ensure_ascii=False, separators=(",", ":")), updated_at),
            )
            self._conn.execute("DELETE FROM gateway_blueprints WHERE workspace_id=? AND kind='guided'", (workspace_id,))
            for kind, field in (("guided", "guided_blueprints"),):
                for blueprint in catalog.get(field, []):
                    self._conn.execute(
                        """INSERT INTO gateway_blueprints(workspace_id,blueprint_id,kind,topic_id,knowledge_point_id,level,status,blueprint_json,updated_at)
                           VALUES (?,?,?,?,?,?,?,?,?)""",
                        (workspace_id, str(blueprint["id"]), kind, str(blueprint["topic_id"]),
                         str(blueprint.get("knowledge_point_id", "legacy_unassigned")), None,
                         str(blueprint.get("status", "draft")),
                         json.dumps(blueprint, ensure_ascii=False, separators=(",", ":")), updated_at),
                    )
        return {"revision": revision, "catalog": catalog, "updated_at": updated_at}




























    # 选择引导教学方案。
    def select_guided_blueprint(self, *, workspace_id: str, topic_id: str) -> dict[str, Any] | None:
        catalog = self.get_teaching_catalog(workspace_id)["catalog"]
        topic = next((item for item in catalog.get("topics", []) if item.get("id") == topic_id), None)
        if topic is None or topic.get("status", "enabled") != "enabled":
            return None
        enabled_points = {point.get("id") for point in topic.get("knowledge_points", []) if point.get("status", "enabled") == "enabled"}
        with self._lock:
            rows = self._conn.execute(
                """SELECT blueprint_json FROM gateway_blueprints
                   WHERE workspace_id=? AND kind='guided' AND topic_id=? AND status='enabled'""",
                (workspace_id, topic_id),
            ).fetchall()
        candidates = [item for item in (json.loads(row["blueprint_json"]) for row in rows) if item.get("knowledge_point_id") in enabled_points]
        return random.choice(candidates) if candidates else None













    # 清理过期事件。
    def prune_events(
        self,
        *,
        retention_days: int,
        max_events_per_session: int,
        now: datetime | None = None,
    ) -> dict[str, int]:
        """Compact terminal-turn streams without touching active turn events."""
        cutoff = (
            (now or datetime.now(timezone.utc)) - timedelta(days=max(1, retention_days))
        ).isoformat()
        terminal_statuses = (
            TurnStatus.COMPLETED.value,
            TurnStatus.FAILED.value,
            TurnStatus.CANCELLED.value,
            TurnStatus.INTERRUPTED.value,
        )
        retained_types = (
            GatewayEventType.MESSAGE_COMPLETED.value,
            GatewayEventType.TURN_COMPLETED.value,
            GatewayEventType.TURN_FAILED.value,
            GatewayEventType.TURN_CANCELLED.value,
        )
        with self._lock, self._conn:
            compacted = self._conn.execute(
                """DELETE FROM gateway_events
                   WHERE created_at < ?
                     AND event_type NOT IN (?,?,?,?)
                     AND turn_id IN (
                       SELECT turn_id FROM gateway_turns WHERE status IN (?,?,?,?)
                     )""",
                (cutoff, *retained_types, *terminal_statuses),
            ).rowcount
            session_rows = self._conn.execute(
                "SELECT DISTINCT session_id FROM gateway_events"
            ).fetchall()
            capped = 0
            for row in session_rows:
                capped += self._conn.execute(
                    """DELETE FROM gateway_events WHERE event_id IN (
                         SELECT e.event_id
                         FROM gateway_events e
                         JOIN gateway_turns t ON t.turn_id=e.turn_id
                         WHERE e.session_id=? AND t.status IN (?,?,?,?)
                         ORDER BY e.created_at DESC, e.sequence DESC, e.event_id DESC
                         LIMIT -1 OFFSET ?
                       )""",
                    (
                        row["session_id"],
                        *terminal_statuses,
                        max(1, max_events_per_session),
                    ),
                ).rowcount
            remaining = int(
                self._conn.execute("SELECT COUNT(*) FROM gateway_events").fetchone()[0]
            )
        return {
            "compacted": max(0, compacted),
            "capped": max(0, capped),
            "remaining": remaining,
        }

    def recover_interrupted(self) -> list[TurnRecord]:
        with self._lock, self._conn:
            rows = self._conn.execute(
                "SELECT turn_id FROM gateway_turns WHERE status IN (?,?)",
                (TurnStatus.ACCEPTED.value, TurnStatus.RUNNING.value),
            ).fetchall()
            recovered = []
            for row in rows:
                recovered.append(
                    self.update_turn(
                        row["turn_id"],
                        TurnStatus.INTERRUPTED,
                        error_kind="gateway_restart",
                        error_message="Gateway restarted before the turn completed.",
                    )
                )
            return recovered

    # 删除会话。
    def delete_session(self, session_id: str) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                """DELETE FROM gateway_learning_evidence WHERE exercise_session_id IN (
                   SELECT id FROM gateway_exercise_sessions WHERE session_id=?)""", (session_id,)
            )
            self._conn.execute(
                """DELETE FROM gateway_exercise_attempts WHERE exercise_question_id IN (
                   SELECT q.id FROM gateway_exercise_questions q
                   JOIN gateway_exercise_sessions s ON s.id=q.exercise_session_id WHERE s.session_id=?)""", (session_id,)
            )
            self._conn.execute(
                """DELETE FROM gateway_exercise_questions WHERE exercise_session_id IN (
                   SELECT id FROM gateway_exercise_sessions WHERE session_id=?)""", (session_id,)
            )
            self._conn.execute("DELETE FROM gateway_exercise_sessions WHERE session_id=?", (session_id,))
            self._conn.execute("DELETE FROM gateway_guided_sessions WHERE session_id=?", (session_id,))
            self._conn.execute("DELETE FROM gateway_turns WHERE session_id=?", (session_id,))


    # 检查组件健康状态。
    def health(self) -> dict[str, Any]:
        with self._lock:
            events = self._conn.execute("SELECT COUNT(*) FROM gateway_events").fetchone()[0]
        return {"database": str(self.path), "durable_events": int(events)}

    # 刷新仓储接口。
    def flush(self) -> None:
        with self._lock:
            self._conn.commit()
            self._conn.execute("PRAGMA wal_checkpoint(PASSIVE)")

    # 关闭组件并释放资源。
    def close(self) -> None:
        with self._lock:
            self._conn.close()

    # 转换 SQLite 轮次记录。
    @staticmethod
    def _turn(row: sqlite3.Row) -> TurnRecord:
        return TurnRecord(
            turn_id=row["turn_id"],
            session_id=row["session_id"],
            workspace_id=row["workspace_id"],
            user_id=row["user_id"],
            status=row["status"],
            input_text=row["input_text"],
            reply_route=row["reply_route"],
            learning_context=(read_learning_context(json.loads(row["learning_context_json"]))
                              if row["learning_context_json"] else None),
            learning_progress=(LearningProgress.model_validate_json(row["learning_progress_json"])
                               if row["learning_progress_json"] else None),
            guided_session=(GuidedSessionRef(
                id=row["guided_session_id"],
                blueprint_id=row["guided_blueprint_id"],
                blueprint_snapshot_sha256=row["guided_blueprint_snapshot_sha256"],
                attempts=int(row["guided_session_attempts"] or 0),
                status=str(row["guided_session_status"] or "active"),
            ) if row["guided_session_id"] else None),
            final_text=row["final_text"],
            error_kind=row["error_kind"],
            error_message=row["error_message"],
            created_at=row["created_at"],
            started_at=row["started_at"],
            completed_at=row["completed_at"],
        )

    # 转换 SQLite 事件记录。
    @staticmethod
    def _event(row: sqlite3.Row) -> GatewayEvent:
        return GatewayEvent(
            event_id=row["event_id"],
            turn_id=row["turn_id"],
            session_id=row["session_id"],
            sequence=row["sequence"],
            type=row["event_type"],
            created_at=row["created_at"],
            payload=json.loads(row["payload_json"] or "{}"),
        )
