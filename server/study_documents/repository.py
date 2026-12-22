"""Synchronous PostgreSQL persistence for personal learning documents."""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256 as hash_bytes
from pathlib import Path
from typing import Iterator
from uuid import UUID, uuid4

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Connection, Engine, make_url


def _engine(dsn: str) -> Engine:
    url = make_url(dsn)
    if url.drivername not in {"postgresql", "postgresql+psycopg"}:
        raise ValueError("Learning documents require PostgreSQL with the psycopg driver")
    if "connect_timeout" not in url.query:
        url = url.update_query_dict({"connect_timeout": "5"})
    return create_engine(url.set(drivername="postgresql+psycopg"), pool_pre_ping=True)


class DocumentMigrationError(RuntimeError):
    """Safe to report from the command line without exposing the DSN."""


def migrate(dsn: str) -> None:
    try:
        engine = _engine(dsn)
        try:
            with engine.begin() as connection:
                connection.execute(text("SELECT pg_advisory_xact_lock(hashtextextended('rag:migrations', 0))"))
                config = Config()
                config.set_main_option("script_location", str(Path(__file__).parent / "migrations"))
                config.attributes["connection"] = connection
                command.upgrade(config, "head")
        finally:
            engine.dispose()
    except DocumentMigrationError:
        raise
    except Exception as error:
        raise DocumentMigrationError(
            f"PostgreSQL document migration failed ({type(error).__name__}). "
            "Check the database URL, connectivity and schema permissions."
        ) from None


class OwnerDeleted(RuntimeError):
    """The account was purged after the request was authenticated."""


@dataclass(frozen=True)
class Document:
    id: UUID
    owner_user_id: str
    workspace_id: str
    filename: str
    format: str
    byte_size: int
    sha256: str
    bucket: str
    object_key: str
    status: str
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class Cleanup:
    id: UUID
    bucket: str
    prefix: str
    attempts: int


def _owner_lock(connection: Connection, owner_user_id: str) -> str:
    digest = hash_bytes(owner_user_id.encode()).hexdigest()
    connection.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:owner_key, 0))"),
        {"owner_key": f"rag:owner:{digest}"},
    )
    return digest


class LockedDocument:
    """Operations on the session holding the document's object-write lock."""

    def __init__(self, connection: Connection, document_id: UUID):
        self.connection = connection
        self.params = {"id": document_id}

    def get(self) -> Document | None:
        with self.connection.begin():
            row = self.connection.execute(
                text("SELECT * FROM rag_documents WHERE id = :id"), self.params,
            ).mappings().one_or_none()
        return Document(**row) if row else None

    def set_status(self, status: str) -> Document | None:
        if status not in {"stored", "failed"}:
            raise ValueError("Expected stored or failed")
        with self.connection.begin():
            row = self.connection.execute(text("""
                UPDATE rag_documents SET status = :status, updated_at = now()
                WHERE id = :id AND status = 'uploading' RETURNING *
            """), {**self.params, "status": status}).mappings().one_or_none()
        return Document(**row) if row else None

    def get_cleanup(self) -> Cleanup | None:
        with self.connection.begin():
            row = self.connection.execute(text("""
                SELECT id, bucket, prefix, attempts FROM rag_object_cleanup
                WHERE id = :id AND next_attempt_at <= now()
            """), self.params).mappings().one_or_none()
        return Cleanup(**row) if row else None

    def complete_cleanup(self) -> None:
        with self.connection.begin():
            self.connection.execute(text("DELETE FROM rag_object_cleanup WHERE id = :id"), self.params)

    def retry_cleanup(self, error: str) -> None:
        with self.connection.begin():
            self.connection.execute(text("""
                UPDATE rag_object_cleanup
                SET attempts = attempts + 1, last_error = :error,
                    next_attempt_at = now() + make_interval(secs => (1 << least(attempts, 10)))
                WHERE id = :id
            """), {**self.params, "error": error[:500]})


class DocumentRepository:
    def __init__(self, dsn: str):
        self.engine = _engine(dsn)

    def close(self) -> None:
        self.engine.dispose()

    def reserve(
        self, owner_user_id: str, workspace_id: str, filename: str, format: str,
        byte_size: int, sha256: str, bucket: str,
    ) -> tuple[Document, bool]:
        scope = {"owner": owner_user_id, "workspace": workspace_id, "sha": sha256}
        with self.engine.begin() as connection:
            digest = _owner_lock(connection, owner_user_id)
            deleted = connection.execute(
                text("SELECT 1 FROM rag_deleted_owners WHERE owner_digest = :digest"), {"digest": digest},
            ).scalar()
            if deleted:
                raise OwnerDeleted("Account deleted")

            row = connection.execute(text("""
                SELECT * FROM rag_documents
                WHERE owner_user_id = :owner AND workspace_id = :workspace AND sha256 = :sha
                FOR UPDATE
            """), scope).mappings().one_or_none()
            if row:
                if row["status"] != "failed":
                    return Document(**row), False
                row = connection.execute(text("""
                    UPDATE rag_documents SET status = 'uploading', updated_at = now()
                    WHERE id = :id RETURNING *
                """), {"id": row["id"]}).mappings().one()
            else:
                document_id = uuid4()
                extension = {"pdf": "pdf", "markdown": "md"}[format]
                key = f"documents/{document_id}/original/source.{extension}"
                row = connection.execute(text("""
                    INSERT INTO rag_documents
                        (id, owner_user_id, workspace_id, filename, format, byte_size, sha256, bucket, object_key, status)
                    VALUES (:id, :owner, :workspace, :filename, :format, :size, :sha, :bucket, :key, 'uploading')
                    RETURNING *
                """), {
                    **scope, "id": document_id, "filename": filename, "format": format,
                    "size": byte_size, "bucket": bucket, "key": key,
                }).mappings().one()
            return Document(**row), True

    def list_documents(self, owner_user_id: str, workspace_id: str) -> list[Document]:
        with self.engine.connect() as connection:
            rows = connection.execute(text("""
                SELECT * FROM rag_documents
                WHERE owner_user_id = :owner AND workspace_id = :workspace AND status = 'stored'
                ORDER BY created_at DESC, id
            """), {"owner": owner_user_id, "workspace": workspace_id}).mappings()
            return [Document(**row) for row in rows]

    def get(self, owner_user_id: str, workspace_id: str, document_id: UUID) -> Document | None:
        with self.engine.connect() as connection:
            row = connection.execute(text("""
                SELECT * FROM rag_documents WHERE id = :id AND owner_user_id = :owner AND workspace_id = :workspace
            """), {"id": document_id, "owner": owner_user_id, "workspace": workspace_id}).mappings().one_or_none()
            return Document(**row) if row else None

    @contextmanager
    def document_lock(self, document_id: UUID) -> Iterator[LockedDocument]:
        # The same physical PG session spans S3 I/O without keeping a SQL
        # transaction open. Never return a session with a lock to the pool.
        params = {"key": f"rag:document:{document_id}"}
        with self.engine.connect() as connection:
            try:
                with connection.begin():
                    connection.execute(text("SELECT pg_advisory_lock(hashtextextended(:key, 0))"), params)
            except BaseException:
                connection.invalidate()
                raise
            try:
                yield LockedDocument(connection, document_id)
            finally:
                try:
                    with connection.begin():
                        connection.execute(text("SELECT pg_advisory_unlock(hashtextextended(:key, 0))"), params)
                except BaseException:
                    connection.invalidate()
                    raise

    def stale_uploads(self, age_seconds: int = 900, limit: int = 16) -> list[UUID]:
        with self.engine.connect() as connection:
            return list(connection.execute(text("""
                SELECT id FROM rag_documents
                WHERE status = 'uploading' AND updated_at <= now() - make_interval(secs => :age)
                ORDER BY updated_at, id LIMIT :limit
            """), {"age": age_seconds, "limit": limit}).scalars())

    def pending_cleanup(self, limit: int = 16) -> list[UUID]:
        with self.engine.connect() as connection:
            return list(connection.execute(text("""
                SELECT id FROM rag_object_cleanup WHERE next_attempt_at <= now()
                ORDER BY next_attempt_at, id LIMIT :limit
            """), {"limit": limit}).scalars())

    def delete(self, owner_user_id: str, workspace_id: str, document_id: UUID) -> bool:
        if document_id is None:
            raise ValueError("A document ID is required for single deletion")
        return bool(self._delete(owner_user_id, workspace_id, document_id))

    def clear(self, owner_user_id: str, workspace_id: str) -> int:
        return self._delete(owner_user_id, workspace_id)

    def delete_owner(self, owner_user_id: str) -> int:
        return self._delete(owner_user_id, purge_owner=True)

    def _delete(
        self, owner_user_id: str, workspace_id: str | None = None,
        document_id: UUID | None = None, *, purge_owner: bool = False,
    ) -> int:
        where = ["owner_user_id = :owner"]
        params = {"owner": owner_user_id}
        if not purge_owner:
            if not workspace_id:
                raise ValueError("A workspace is required for scoped deletion")
            where.append("workspace_id = :workspace")
            params["workspace"] = workspace_id
        if document_id is not None:
            where.append("id = :id")
            params["id"] = document_id
        with self.engine.begin() as connection:
            digest = _owner_lock(connection, owner_user_id)
            if purge_owner:
                connection.execute(text("""
                    INSERT INTO rag_deleted_owners (owner_digest) VALUES (:digest) ON CONFLICT DO NOTHING
                """), {"digest": digest})
                connection.execute(text("""
                    WITH removed AS (
                        DELETE FROM rag_mind_maps
                        WHERE owner_user_id=:owner AND document_id IS NULL RETURNING id, bucket, prefix
                    )
                    INSERT INTO rag_object_cleanup (id, bucket, prefix)
                    SELECT id, bucket, prefix FROM removed ON CONFLICT DO NOTHING
                """), {"owner": owner_user_id})
            # The cleaner serializes with outstanding object writers. They
            # cannot republish a deleted row, and their objects will be removed.
            result = connection.execute(text(f"""
                WITH removed AS (
                    DELETE FROM rag_documents WHERE {" AND ".join(where)} RETURNING id, bucket
                )
                INSERT INTO rag_object_cleanup (id, bucket, prefix)
                SELECT id, bucket, 'documents/' || id::text || '/' FROM removed
            """), params)
            return result.rowcount
