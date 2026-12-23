"""Mappings for historical human tutoring records kept after feature removal."""

from datetime import datetime

from sqlalchemy import CheckConstraint, ForeignKey, Index, Integer, JSON, String, Text, UniqueConstraint, text
from sqlalchemy.dialects.mysql import DATETIME
from sqlalchemy.orm import Mapped, mapped_column

from server.infrastructure.database.mysql.base import Base, UUID
from server.infrastructure.database.mysql.table_comments import TABLE_COMMENTS


class TutoringPair(Base):
    __tablename__ = "nlp_tutoring_pairs"
    __table_args__ = (
        UniqueConstraint("workspace_id", "teacher_id", "active_slot", name="uq_tutoring_active_teacher"),
        UniqueConstraint("workspace_id", "student_id", "active_slot", name="uq_tutoring_active_student"),
        CheckConstraint("teacher_id <> student_id", name="distinct_accounts"),
        CheckConstraint(
            "(archived_at IS NULL AND active_slot IS NOT NULL AND active_slot = 1) OR "
            "(archived_at IS NOT NULL AND active_slot IS NULL)", name="active_slot",
        ),
        Index("ix_tutoring_pair_teacher", "teacher_id", "archived_at"),
        Index("ix_tutoring_pair_student", "student_id", "archived_at"),
        {"comment": TABLE_COMMENTS[__tablename__]},
    )

    id: Mapped[str] = mapped_column(UUID, primary_key=True)
    workspace_id: Mapped[str] = mapped_column(UUID, ForeignKey("nlp_workspaces.id"), nullable=False)
    teacher_id: Mapped[str] = mapped_column(UUID, ForeignKey("nlp_users.id"), nullable=False)
    student_id: Mapped[str] = mapped_column(UUID, ForeignKey("nlp_users.id"), nullable=False)
    active_slot: Mapped[int | None] = mapped_column(Integer)
    archived_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=6))
    teacher_seen: Mapped[int] = mapped_column(Integer, server_default="0", nullable=False)
    student_seen: Mapped[int] = mapped_column(Integer, server_default="0", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6), server_default=text("(utc_timestamp(6))"), nullable=False)


class TutoringAssignment(Base):
    __tablename__ = "nlp_tutoring_assignments"
    __table_args__ = (
        Index("ix_tutoring_assignment_pair", "pair_id", "created_at"),
        {"comment": TABLE_COMMENTS[__tablename__]},
    )

    id: Mapped[str] = mapped_column(UUID, primary_key=True)
    pair_id: Mapped[str] = mapped_column(UUID, ForeignKey("nlp_tutoring_pairs.id"), nullable=False)
    knowledge_point_id: Mapped[str | None] = mapped_column(UUID)
    title: Mapped[str] = mapped_column(String(128), nullable=False)
    prompt: Mapped[str] = mapped_column(Text, nullable=False)
    reference_answer: Mapped[str] = mapped_column(Text, nullable=False)
    rubric: Mapped[list] = mapped_column(JSON, nullable=False)
    answer: Mapped[str | None] = mapped_column(Text)
    submitted_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=6))
    ai_review: Mapped[dict | None] = mapped_column(JSON)
    score: Mapped[int | None] = mapped_column(Integer)
    feedback: Mapped[str | None] = mapped_column(Text)
    reviewed_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=6))
    created_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6), server_default=text("(utc_timestamp(6))"), nullable=False)


class TutoringMessage(Base):
    __tablename__ = "nlp_tutoring_messages"
    __table_args__ = (
        UniqueConstraint("pair_id", "sender_id", "client_id", name="uq_tutoring_message_retry"),
        Index("ix_tutoring_message_pair", "pair_id", "id"),
        {"comment": TABLE_COMMENTS[__tablename__]},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    pair_id: Mapped[str] = mapped_column(UUID, ForeignKey("nlp_tutoring_pairs.id"), nullable=False)
    sender_id: Mapped[str] = mapped_column(UUID, ForeignKey("nlp_users.id"), nullable=False)
    client_id: Mapped[str] = mapped_column(UUID, nullable=False)
    assignment_id: Mapped[str | None] = mapped_column(UUID, ForeignKey("nlp_tutoring_assignments.id"))
    body: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DATETIME(fsp=6), server_default=text("(utc_timestamp(6))"), nullable=False)
