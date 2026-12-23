"""Validation of auxiliary generation parameters."""

from pydantic import BaseModel, ConfigDict, Field

class UtilityTaskTemperatures(BaseModel):
    model_config = ConfigDict(extra="forbid")

    security_detection: float = Field(0.1, ge=0, le=2)
    casual_chat: float = Field(0.8, ge=0, le=2)
    emotional_support: float = Field(0.6, ge=0, le=2)
    intent_classification: float = Field(0.1, ge=0, le=2)
    conversation_summary: float = Field(0.2, ge=0, le=2)
    context_compression: float = Field(0.1, ge=0, le=2)
    conversation_title: float = Field(0.1, ge=0, le=2)
    personalization_extract: float = Field(0.1, ge=0, le=2)
    memory_recall_gate: float = Field(0.1, ge=0, le=2)
    memory_merge: float = Field(0.1, ge=0, le=2)
    memory_reflection: float = Field(0.1, ge=0, le=2)
    mastery_assessment: float = Field(0.1, ge=0, le=2)
    mind_map: float = Field(0.1, ge=0, le=2)


