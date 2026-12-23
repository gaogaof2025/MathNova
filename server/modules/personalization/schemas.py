from typing import Literal
from datetime import date
from pydantic import BaseModel, Field, ConfigDict, PositiveInt

from server.infrastructure.config.settings import settings


class Policy(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool = True
    extraction_limit: int = Field(5, ge=1, le=5)
    retrieval_candidates: PositiveInt = 20
    similarity_threshold: float = Field(0.42, ge=0, le=1)
    top_k: PositiveInt = 3
    merge_threshold: float = Field(0.78, ge=0, le=1)
    merge_candidates: PositiveInt = 3
    evidence_window: PositiveInt = 10
    evidence_count: PositiveInt = 3
    confidence: float = Field(0.8, ge=0, le=1)
    capacity: PositiveInt = 200
    reflection_count: PositiveInt = 20
    reflection_days: PositiveInt = 7
    reflection_group: PositiveInt = 5
    extract_tokens: PositiveInt = 2048
    gate_tokens: PositiveInt = 256
    merge_tokens: PositiveInt = 512
    reflect_tokens: PositiveInt = 1024


policy = Policy.model_validate(settings._config.get("personalization", {}))


class Candidate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, strict=True)
    category: Literal[
        "profile",
        "preference",
        "learning_difficulty",
        "experience",
        "goal",
        "common_error",
        "feedback",
        "memory",
        "all",
    ]
    field: str = Field("", max_length=64)
    condition: Literal["always", "explain", "socratic", "simple", "complex"] = "always"
    value: str | int | bool | None = None
    content: str = Field("", max_length=240)
    confidence: float = Field(ge=0, le=1)
    importance: float = Field(0.6, ge=0, le=1)
    evidence: str = Field(min_length=2, max_length=300)
    source: Literal["explicit", "implicit"] = "explicit"
    action: Literal["save", "forget"] = "save"
    deadline: date | None = None

    @property
    def key(self):
        return f"{self.field}:{self.condition}"
