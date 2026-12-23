"""Claim ingestion work and persist all chunks in a single transaction."""

from dataclasses import asdict, dataclass
from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import text

from server.modules.documents.repository import Document
from .terms import TEXT_VECTOR_SQL, index_terms


RETRIEVAL_READY_SQL = """
    v.status='ready' AND v.embedding_status='ready'
    AND v.chunk_count>0 AND v.embedding_count=v.chunk_count
    AND NOT EXISTS (
        SELECT 1 FROM rag_chunks unindexed
        WHERE unindexed.version_id=v.id AND unindexed.search_vector IS NULL
    )
"""


class LostClaim(Exception):
    """This job was deleted, reclaimed or stopped before publication."""


@dataclass(frozen=True)
class Job:
    id: UUID
    lease: UUID
    doc: Document
    batch_id: str | None
    batch_started_at: datetime | None
    attempts: int

    @property
    def params(self):
        return {"id": self.id, "lease": self.lease}


@dataclass(frozen=True)
class PdfPart:
    ordinal: int
    page_start: int
    page_end: int
    batch_id: str | None
    batch_started_at: datetime | None
    completed: bool

    @property
    def cache_key(self):
        """ZIP object name relative to this index version's artifact prefix."""
        return f"parts/{self.ordinal:06d}/mineru.zip"


def _lock_claim(conn, job):
    if conn.execute(text("""
        SELECT id FROM rag_index_versions WHERE id=:id AND lease=:lease FOR UPDATE
    """), job.params).scalar_one_or_none() is None:
        raise LostClaim()


def _load_pdf_parts(conn, version_id):
    rows = conn.execute(text("""
        SELECT ordinal, page_start, page_end, batch_id, batch_started_at, completed
        FROM rag_pdf_parts WHERE version_id=:id ORDER BY ordinal
    """), {"id": version_id}).mappings()
    return [PdfPart(**row) for row in rows]


def queue_embedding_retry(conn, document_id):
    return conn.execute(text("""
        UPDATE rag_index_versions SET embedding_status='queued', embedding_error=NULL,
            embedding_attempts=0, embedding_due_at=now(), embedding_lease=NULL
        WHERE document_id=:id AND status='ready' AND embedding_status='failed'
    """), {"id": document_id}).rowcount > 0


class RagRepository:
    def __init__(self, engine):
        self.engine = engine

    def claim(self):
        with self.engine.begin() as conn:
            conn.execute(text("""
                INSERT INTO rag_index_versions(document_id)
                SELECT d.id FROM rag_documents d
                WHERE d.status = 'stored' AND NOT EXISTS (
                    SELECT 1 FROM rag_index_versions v WHERE v.document_id = d.id
                ) ORDER BY d.created_at LIMIT 64 FOR KEY SHARE OF d
                ON CONFLICT(document_id) DO NOTHING
            """))
            row = conn.execute(text("""
                UPDATE rag_index_versions SET lease=:lease, status='processing',
                    due_at=now()+interval '3 minutes'
                WHERE id=(SELECT id FROM rag_index_versions
                          WHERE status IN ('queued','processing') AND due_at<=now()
                          ORDER BY due_at, id LIMIT 1 FOR UPDATE SKIP LOCKED)
                RETURNING *
            """), {"lease": uuid4()}).mappings().one_or_none()
            if row is None:
                return None
            doc = conn.execute(text("SELECT * FROM rag_documents WHERE id=:id"),
                               {"id": row["document_id"]}).mappings().one()
            return Job(row["id"], row["lease"], Document(**doc), row["batch_id"],
                       row["batch_started_at"], row["attempts"])

    def _update(self, job, assignment, **params):
        with self.engine.begin() as conn:
            result = conn.execute(text("UPDATE rag_index_versions SET " + assignment
                                       + " WHERE id=:id AND lease=:lease"), {**job.params, **params})
            if not result.rowcount:
                raise LostClaim()

    def renew(self, job):
        self._update(job, "due_at=now()+interval '3 minutes'")

    def pdf_parts(self, job) -> list[PdfPart]:
        with self.engine.begin() as conn:
            _lock_claim(conn, job)
            return _load_pdf_parts(conn, job.id)

    def plan_pdf_parts(self, job, ranges: list[tuple[int, int]]) -> list[PdfPart]:
        """Install the complete immutable plan once, before submitting any part."""
        with self.engine.begin() as conn:
            _lock_claim(conn, job)
            existing = _load_pdf_parts(conn, job.id)
            if existing:
                return existing
            expected_start = 1
            values = []
            for ordinal, (first, last) in enumerate(ranges, start=1):
                if first != expected_start or last < first:
                    raise ValueError("PDF page ranges must be contiguous and start at page 1")
                values.append({"id": job.id, "ordinal": ordinal, "first": first, "last": last})
                expected_start = last + 1
            if not values:
                raise ValueError("A PDF plan requires at least one page range")
            conn.execute(text("""
                INSERT INTO rag_pdf_parts(version_id, ordinal, page_start, page_end)
                VALUES (:id, :ordinal, :first, :last)
            """), values)
            return _load_pdf_parts(conn, job.id)

    def part_submitted(self, job, ordinal, batch_id):
        with self.engine.begin() as conn:
            _lock_claim(conn, job)
            result = conn.execute(text("""
                UPDATE rag_pdf_parts SET batch_id=:batch, batch_started_at=now()
                WHERE version_id=:id AND ordinal=:ordinal AND NOT completed AND batch_id IS NULL
            """), {"id": job.id, "ordinal": ordinal, "batch": batch_id})
            if not result.rowcount:
                raise ValueError("PDF part is not awaiting submission")
            conn.execute(text("""
                UPDATE rag_index_versions SET attempts=0, lease=NULL, due_at=now()+interval '4 seconds'
                WHERE id=:id
            """), {"id": job.id})

    def part_completed(self, job, ordinal):
        """A verified ZIP is in RustFS. Keep the lease for the next part or merge."""
        with self.engine.begin() as conn:
            _lock_claim(conn, job)
            if not conn.execute(text("""
                UPDATE rag_pdf_parts SET completed=true WHERE version_id=:id AND ordinal=:ordinal
            """), {"id": job.id, "ordinal": ordinal}).rowcount:
                raise ValueError("Unknown PDF part")

    def reset_part(self, job, ordinal):
        """Schedule only the completed part whose cached export cannot be read."""
        with self.engine.begin() as conn:
            _lock_claim(conn, job)
            result = conn.execute(text("""
                UPDATE rag_pdf_parts SET completed=false, batch_id=NULL, batch_started_at=NULL
                WHERE version_id=:id AND ordinal=:ordinal AND completed
            """), {"id": job.id, "ordinal": ordinal})
            if not result.rowcount:
                raise ValueError("PDF part has no completed export to reset")
            conn.execute(text("""
                UPDATE rag_index_versions SET status='queued', due_at=now(), lease=NULL, attempts=0,
                    error=NULL WHERE id=:id
            """), {"id": job.id})

    def submitted(self, job, batch):
        self._update(job, "batch_id=:batch, batch_started_at=now(), attempts=0, "
                          "lease=NULL, due_at=now()+interval '4 seconds'", batch=batch)

    def pending(self, job):
        self._update(job, "lease=NULL, attempts=0, due_at=now()+interval '8 seconds'")

    def discard_batch(self, job, *, part_ordinal=None):
        if part_ordinal is None:
            self._update(job, "batch_id=NULL, batch_started_at=NULL")
            return
        with self.engine.begin() as conn:
            _lock_claim(conn, job)
            conn.execute(text("""
                UPDATE rag_pdf_parts SET batch_id=NULL, batch_started_at=NULL
                WHERE version_id=:id AND ordinal=:ordinal AND NOT completed
            """), {"id": job.id, "ordinal": part_ordinal})

    def failed(self, job, message, retry=False):
        self._update(job, "lease=NULL, attempts=attempts+1, error=:message, status=:status, "
                          "due_at=now()+make_interval(secs => :delay)",
                     message=message, status="queued" if retry else "failed",
                     delay=5 * 2 ** min(job.attempts, 5))

    def publish(self, job, chunks, image_failures):
        with self.engine.begin() as conn:
            if not conn.execute(text("""
                UPDATE rag_index_versions SET lease=NULL,status='ready',error=NULL,
                    chunk_count=:size,image_failures=:failures,attempts=0,
                    embedding_status='queued',embedding_count=0,embedding_attempts=0,
                    embedding_due_at=now(),embedding_lease=NULL,embedding_error=NULL
                WHERE id=:id AND lease=:lease
            """), {**job.params, "size": len(chunks), "failures": image_failures}).rowcount:
                raise LostClaim()
            conn.execute(text("DELETE FROM rag_chunks WHERE version_id=:id"), {"id": job.id})
            insert = text(f"""
                INSERT INTO rag_chunks(version_id,ordinal,content,token_count,heading_path,line_start,
                                       line_end,page_start,page_end,images,search_vector)
                VALUES(:version_id,:ordinal,:content,:token_count,:heading_path,:line_start,
                       :line_end,:page_start,:page_end,:images,{TEXT_VECTOR_SQL})
            """)
            for start in range(0, len(chunks), 250):
                conn.execute(insert, [dict(version_id=job.id, **asdict(c),
                                           **index_terms(job.doc.filename, c.heading_path, c.content))
                                      for c in chunks[start:start + 250]])

    def statuses(self, document_ids, *, include_embedding=False):
        if not document_ids:
            return {}
        with self.engine.connect() as conn:
            embedding_columns = ", embedding_status, embedding_count, embedding_error" if include_embedding else ""
            rows = conn.execute(text(f"""
                SELECT document_id, status, chunk_count, image_failures, error{embedding_columns},
                       ({RETRIEVAL_READY_SQL}) AS retrieval_ready
                FROM rag_index_versions v
                WHERE document_id=ANY(:ids)
            """), {"ids": document_ids}).mappings()
            return {r["document_id"]: dict(r) for r in rows}

    def retry(self, document_id, *, reparse=True, retry_embeddings=False):
        with self.engine.begin() as conn:
            if retry_embeddings and queue_embedding_retry(conn, document_id):
                return
            conn.execute(text("""
                UPDATE rag_index_versions SET status='queued', due_at=now(), attempts=0, error=NULL,
                    embedding_lease=NULL
                WHERE document_id=:id AND (status='failed' OR (:reparse AND status='ready'))
            """), {"id": document_id, "reparse": reparse})
