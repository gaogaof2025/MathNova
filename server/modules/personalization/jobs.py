"""Transactional job queue. Only the current lease can commit a result."""

import uuid
from functools import lru_cache
from datetime import datetime, timezone, timedelta
from sqlalchemy import create_engine, select, update, func, text, exists
from sqlalchemy.dialects.mysql import insert

from server.infrastructure.config.settings import settings
from server.infrastructure.database.mysql.models import (
    OutboxMessageModel as Outbox,
    PersonalizationJobModel as Job,
    UserModel,
)
from .schemas import policy

jobs = Job.__table__
MAX_ATTEMPTS = 4


@lru_cache(maxsize=1)
def engine():
    return create_engine(
        settings.NLP_AGENT_DATABASE_URL.replace(
            "mysql+aiomysql://", "mysql+pymysql://"
        ),
        pool_pre_ping=True,
        pool_size=4,
        pool_timeout=3,
    )


def now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def enqueue_turn(conn, turn):
    if policy.enabled:
        conn.execute(
            text("""
            INSERT INTO nlp_personalization_jobs(user_id,workspace_id,kind,job_key,target)
            SELECT user_id,workspace_id,'turn',CONCAT('turn:',id),id FROM nlp_turns
            WHERE id=:id AND status='completed' AND COALESCE(reply_route,'study')='study'
            AND CHAR_LENGTH(TRIM(input_text))>0
            ON DUPLICATE KEY UPDATE job_key=nlp_personalization_jobs.job_key
        """),
            {"id": turn},
        )


def relay_completed_turns(limit: int = 32) -> None:
    """Move durable notices to the job queue. A failure leaves notices for retry."""
    if not policy.enabled:
        return
    with engine().begin() as conn:
        # A non-locking read avoids blocking new replies while the jobs table
        # is unavailable. Concurrent relays are safe via the unique job key.
        notices = conn.execute(
            select(Outbox.id, Outbox.payload_json)
            .where(Outbox.status == "personalization", Outbox.topic == "turn.completed")
            .order_by(Outbox.available_at, Outbox.id)
            .limit(limit)
        ).all()
        if not notices:
            return
        for notice in notices:
            enqueue_turn(conn, notice.payload_json["turn_id"])
        conn.execute(
            Outbox.__table__.delete().where(Outbox.id.in_([n.id for n in notices]))
        )


def enqueue(conn, scope, kind, target, version):
    stmt = insert(jobs).values(
        user_id=scope.user_id,
        workspace_id=scope.workspace_id,
        kind=kind,
        target=target,
        job_key=f"{kind}:{target}:{version}",
    )
    conn.execute(stmt.on_duplicate_key_update(job_key=stmt.inserted.job_key))


def claim():
    # Serialize turns per student. Prefer indexing newly saved records so
    # semantic merging sees them even if several turns were already queued.
    prior = jobs.alias("prior")
    blocked = exists(
        select(prior.c.id).where(
            prior.c.user_id == Job.user_id,
            prior.c.id < Job.id,
            prior.c.status.in_(("pending", "running")),
            prior.c.kind.in_(("turn", "legacy")),
        )
    )
    with engine().begin() as c:
        row = c.execute(
            select(jobs)
            .where(
                Job.status.in_(("pending", "running")),
                Job.due_at <= func.utc_timestamp(6),
                (~Job.kind.in_(("turn", "legacy")) | ~blocked),
            )
            .order_by((Job.kind != "index"), Job.due_at, Job.id)
            .limit(1)
            .with_for_update(skip_locked=True)
        ).first()
        if not row:
            return
        if row.attempts >= MAX_ATTEMPTS:
            c.execute(
                update(jobs).where(Job.id == row.id).values(status="failed", lease=None)
            )
            return
        c.execute(
            update(jobs)
            .where(Job.id == row.id)
            .values(
                status="running",
                attempts=row.attempts + 1,
                lease=str(uuid.uuid4()),
                due_at=now() + timedelta(minutes=4),
            )
        )
        return c.execute(select(jobs).where(Job.id == row.id)).one()


def finish(job, apply=None, error=None):
    with engine().begin() as c:
        if not c.scalar(
            select(UserModel.id).where(UserModel.id == job.user_id).with_for_update()
        ):
            c.execute(jobs.delete().where(Job.id == job.id))
            return False
        if not c.scalar(
            select(Job.id)
            .where(
                Job.id == job.id,
                Job.lease == job.lease,
                Job.status == "running",
                Job.due_at > func.utc_timestamp(6),
            )
            .with_for_update()
        ):
            return False
        if apply:
            apply(c, job)
        status = (
            "done"
            if error is None
            else "failed"
            if job.attempts >= MAX_ATTEMPTS
            else "pending"
        )
        c.execute(
            update(jobs)
            .where(Job.id == job.id)
            .values(
                status=status,
                lease=None,
                error=type(error).__name__ if error else None,
                due_at=now() + timedelta(seconds=2**job.attempts),
            )
        )
        return True
