from typing import Literal
from pydantic import BaseModel, Field, ConfigDict, PositiveInt

from server.infrastructure.config.settings import settings


class Policy(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool = True
    extraction_limit: int = Field(5, ge=1, le=5)
    summary_similarity_threshold: float = Field(0.6, ge=0, le=1)
    evidence_window: PositiveInt = 10
    evidence_count: PositiveInt = 3
    confidence: float = Field(0.8, ge=0, le=1)
    extract_tokens: PositiveInt = 2048


policy = Policy.model_validate(settings._config.get("personalization", {}))


class Candidate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, strict=True)
    category: Literal[
        "profile",
        "preference",
        "all",
    ]
    field: str = Field("", max_length=64)
    condition: Literal["always", "explain", "socratic", "simple", "complex"] = "always"
    value: str | int | bool | None = None
    confidence: float = Field(ge=0, le=1)
    evidence: str = Field(min_length=2, max_length=300)
    source: Literal["explicit", "implicit"] = "explicit"
    action: Literal["save", "forget"] = "save"

    @property
    def key(self):
        return f"{self.field}:{self.condition}"
