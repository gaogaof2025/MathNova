from typing import Literal
from pydantic import BaseModel, ConfigDict, Field


class TeachingPreferences(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    explanation_detail: Literal["concise", "moderate", "detailed"] = "moderate"
    hint_strategy: Literal["single", "progressive"] = "single"
    alternative_solutions: bool = False
    exercise_type: Literal["basic", "comprehensive", "extension"] = "basic"
    exercise_count: int = Field(2, ge=1, le=10)
    transfer_practice: bool = True
    knowledge_summary: bool = True
    error_analysis: bool = True
