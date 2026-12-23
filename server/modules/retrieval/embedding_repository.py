"""Claim embedding batches and persist them while their source version is current."""

from dataclasses import dataclass
import json
from uuid import UUID, uuid4

from sqlalchemy import text

from .repository import LostClaim, queue_embedding_retry


MODEL = "text-embedding-v4"


@dataclass(frozen=True)
class EmbeddingJob:
    version_id: UUID
    lease: UUID
    attempts: int

    @property
    def params(self):
        return {"id": self.version_id, "lease": self.lease}


@dataclass(frozen=True)
class EmbeddingInput:
    ordinal: int
    content: str


class EmbeddingRepository:
    def __init__(self, engine):
        self.engine = engine

    def claim(self) -> EmbeddingJob | None:
        with self.engine.begin() as conn:
            row = conn.execute(text("""
                UPDATE rag_index_versions SET embedding_lease=:lease, embedding_status='processing',
                    embedding_due_at=now()+interval '3 minutes'
                WHERE id=(
                    SELECT id FROM rag_index_versions
                    WHERE status='ready' AND chunk_count>0
                        AND embedding_status IN ('queued','processing') AND embedding_due_at<=now()
                        AND NOT EXISTS (SELECT 1 FROM rag_chunks c WHERE c.version_id=rag_index_versions.id AND c.security_version=0)
                    ORDER BY embedding_due_at, id LIMIT 1 FOR UPDATE SKIP LOCKED
                )
                RETURNING id, embedding_lease, embedding_attempts
            """), {"lease": uuid4()}).one_or_none()
            return EmbeddingJob(*row) if row else None

    def missing_chunks(self, job: EmbeddingJob, limit: int) -> list[EmbeddingInput]:
        with self.engine.connect() as conn:
            rows = conn.execute(text("""
                SELECT c.ordinal, c.content
                FROM rag_chunks c JOIN rag_index_versions v ON v.id=c.version_id
                WHERE c.version_id=:id AND v.status='ready' AND v.embedding_lease=:lease AND c.security_version=1
                    AND NOT EXISTS (
                        SELECT 1 FROM rag_chunk_embeddings e
                        WHERE e.version_id=c.version_id AND e.ordinal=c.ordinal AND e.model=:model
                    )
                ORDER BY c.ordinal LIMIT :limit
            """), {**job.params, "limit": limit, "model": MODEL})
            return [EmbeddingInput(*row) for row in rows]

    def save(self, job, model, batch):
        rows = [{"id": job.version_id, "ordinal": chunk.ordinal, "model": model,
                 "vector": json.dumps(vector, allow_nan=False, separators=(",", ":"))}
                for chunk, vector in batch]
        with self.engine.begin() as conn:
            # Lock before inserting: deleting or reparsing the document invalidates the old lease.
            expected = conn.execute(text("""
                SELECT chunk_count FROM rag_index_versions
                WHERE id=:id AND status='ready' AND embedding_lease=:lease
                FOR UPDATE
            """), job.params).scalar_one_or_none()
            if expected is None:
                raise LostClaim()
            if rows:
                conn.execute(text("""
                    INSERT INTO rag_chunk_embeddings(version_id,ordinal,model,embedding)
                    VALUES(:id,:ordinal,:model,:vector)
                    ON CONFLICT (version_id,ordinal) DO UPDATE
                    SET model=EXCLUDED.model, embedding=EXCLUDED.embedding
                """), rows)
            counts = conn.execute(text("""
                SELECT count(*) AS chunks, count(e.ordinal) AS vectors
                FROM rag_chunks c LEFT JOIN rag_chunk_embeddings e
                  ON e.version_id=c.version_id AND e.ordinal=c.ordinal AND e.model=:model
                WHERE c.version_id=:id
            """), {**job.params, "model": MODEL}).one()
            if counts.chunks != expected or not expected or (not rows and counts.vectors != expected):
                raise ValueError("Inconsistent learning document index")
            conn.execute(text("""
                UPDATE rag_index_versions SET embedding_status=:status, embedding_count=:count,
                    embedding_attempts=0, embedding_lease=NULL, embedding_due_at=now(), embedding_error=NULL
                WHERE id=:id
            """), {**job.params, "count": counts.vectors,
                   "status": "ready" if counts.vectors == expected else "queued"})

    def fail(self, job, message, *, retryable):
        with self.engine.begin() as conn:
            result = conn.execute(text("""
                UPDATE rag_index_versions SET embedding_status=:status, embedding_lease=NULL,
                    embedding_error=:message, embedding_attempts=embedding_attempts+1,
                    embedding_due_at=now()+make_interval(secs => :delay)
                WHERE id=:id AND status='ready' AND embedding_lease=:lease
            """), {**job.params, "status": "queued" if retryable else "failed",
                   "message": message, "delay": 5 * 2 ** min(job.attempts, 5)})
            if not result.rowcount:
                raise LostClaim()

    def retry(self, document_id: UUID):
        with self.engine.begin() as conn:
            queue_embedding_retry(conn, document_id)
