"""Structured learning state shared by Web adapters, Gateway, and Coordinator."""

from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator
from server.runtime.context.conversation import ConversationHistory


def guided_full_answer_requested(text: str) -> bool:
    """Only the current student's explicit request can override guided teaching."""
    plain = text.partition("---附件---")[0]
    if re.search(r"(?:不要|别|不用|不必|不想|不能)\s*(?:直接|给|告诉|完整)", plain):
        return False
    return bool(re.search(
        r"直接(?:告诉我|告诉|给我|给|说出|说|写出|回答|给出)(?:这道题的|最终)?(?:答案|结果|解法)|"
        r"(?:给我|告诉我|写出|给出|提供|展示)(?:这道题的)?完整(?:解法|答案|解题过程|步骤)",
        plain,
    ))


def knowledge_point_ids(blueprint: dict[str, Any]) -> list[str]:
    """Resolve knowledge-point refs from both legacy and current blueprint shapes."""
    single = blueprint.get("knowledge_point_id")
    if single:
        return [str(single)]
    many = blueprint.get("knowledge_point_ids")
    if isinstance(many, list):
        return [str(item) for item in many if item]
    return []


class LearningContext(BaseModel):
    """The learner-selected policy for one turn; never encoded into user text."""

    model_config = ConfigDict(extra="forbid")

    topic_id: str | None = Field(default=None, min_length=1, max_length=64)
    topic_name: str = Field(default="", max_length=120)
    level: Literal["beginner", "intermediate", "advanced"] = "beginner"
    mode: Literal["explain", "socratic"] = "explain"

    @model_validator(mode="before")
    @classmethod
    def _read_legacy_topic(cls, value: object) -> object:
        if not isinstance(value, dict):
            return value
        data = dict(value)
        legacy_topic = data.pop("topic", None)
        if legacy_topic and not data.get("topic_name"):
            data["topic_name"] = legacy_topic
        return data

    @property
    def topic(self) -> str:
        """Compatibility view for legacy prompt and transcript callers."""
        return self.topic_name




class LearningProgress(BaseModel):
    """Small session-scoped state that survives context compaction."""

    model_config = ConfigDict(extra="forbid")

    objective: str = Field(default="", max_length=500)
    stage: str = Field(default="start", max_length=120)
    known_concepts: list[str] = Field(default_factory=list, max_length=30)
    misconceptions: list[str] = Field(default_factory=list, max_length=20)
    last_question: str = Field(default="", max_length=2_000)
    attempts: int = Field(default=0, ge=0, le=1000)


class TeachingMaterials(BaseModel):
    """Server-owned prompt material resolved from the teacher catalogue."""

    model_config = ConfigDict(extra="forbid")

    learning_topic: dict[str, Any] = Field(default_factory=dict)
    guided_session: dict[str, Any] = Field(default_factory=dict)
    guided_blueprint: dict[str, Any] = Field(default_factory=dict)
    acknowledge_emotion: bool = False
    conversation_history: ConversationHistory | None = None
    concept_mastery: dict[str, str] = Field(default_factory=dict)


def default_progress(context: LearningContext) -> LearningProgress:
    return LearningProgress(objective=f"学习并掌握{context.topic_name}" if context.topic_id else "")


def read_learning_context(value: dict[str, Any]) -> LearningContext:
    """Normalize persisted modes from retired teaching workflows."""
    if value.get("mode") in {"practice", "review"}:
        value = {**value, "mode": "explain"}
    return LearningContext.model_validate(value)
