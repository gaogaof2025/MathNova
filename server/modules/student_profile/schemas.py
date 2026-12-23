from typing import Literal
from pydantic import BaseModel, Field, ConfigDict


class StudentProfile(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    education_stage: Literal["小学", "初中", "高中"] | None = None
    grade: int | None = Field(None, ge=1, le=12)
    textbook_version: str | None = Field(None, min_length=2, max_length=60)
    learning_background: str | None = Field(None, min_length=2, max_length=160)
