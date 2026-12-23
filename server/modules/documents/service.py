"""Preserve document originals and coordinate their PostgreSQL lifecycle."""

from __future__ import annotations

import hashlib
import logging
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING, BinaryIO
from uuid import UUID

from botocore.exceptions import BotoCoreError, ClientError

from server.modules.documents.repository import Document, DocumentRepository

if TYPE_CHECKING:
    from server.modules.documents.object_store import S3DocumentStore

logger = logging.getLogger(__name__)
STORAGE_ERRORS = (BotoCoreError, ClientError, OSError)
_STALE_SECONDS = 900


class OriginalNotStored(Exception):
    """The object store could not confirm that the complete original was saved."""


class DocumentGone(Exception):
    """The upload was deleted while in progress."""


class StudyDocumentService:
    def __init__(
        self, repository: DocumentRepository, object_store: S3DocumentStore, bucket: str
    ):
        self.repository = repository
        self.object_store = object_store
        self.bucket = bucket
        self.ingestion = None
        self.embedding = None

    def upload(
        self,
        owner: str,
        workspace: str,
        name: str,
        file_format: str,
        stream: BinaryIO,
        size: int,
    ) -> tuple[Document, bool]:
        stream.seek(0)
        checksum = hashlib.file_digest(stream, "sha256").hexdigest()
        stream.seek(0)
        doc, should_upload = self.repository.reserve(
            owner,
            workspace,
            name,
            file_format,
            size,
            checksum,
            self.bucket,
        )
        if not should_upload:
            return doc, False

        with self.repository.document_lock(doc.id) as locked:
            doc = locked.get()
            if doc is None:
                raise DocumentGone()
            if doc.status != "uploading":
                return doc, False
            content_type = (
                "application/pdf" if file_format == "pdf" else "text/markdown"
            )
            try:
                self.object_store.put_original(
                    doc.bucket, doc.object_key, stream, content_type, checksum
                )
            except STORAGE_ERRORS as error:
                # PUT may have succeeded before the connection failed. HEAD below decides.
                logger.warning(
                    "Document %s upload needs verification (%s)",
                    doc.id,
                    type(error).__name__,
                )
            # A transient HEAD failure leaves 'uploading' intact for the recovery worker.
            observed = self.object_store.stat_original(doc.bucket, doc.object_key)
            if observed != (size, checksum):
                if observed is not None:
                    self.object_store.delete_prefix(doc.bucket, f"documents/{doc.id}/")
                locked.set_status("failed")
                raise OriginalNotStored()
            saved = locked.set_status("stored")
            if saved is None:
                raise DocumentGone()
            return saved, True

    def maintain_once(self) -> None:
        for document_id in self.repository.pending_cleanup():
            with self.repository.document_lock(document_id) as locked:
                task = locked.get_cleanup()
                if task is None:
                    continue
                try:
                    self.object_store.delete_prefix(task.bucket, task.prefix)
                except STORAGE_ERRORS as error:
                    locked.retry_cleanup(type(error).__name__)
                    logger.warning(
                        "Document %s object cleanup failed (%s)",
                        document_id,
                        type(error).__name__,
                    )
                else:
                    locked.complete_cleanup()

        for document_id in self.repository.stale_uploads(age_seconds=_STALE_SECONDS):
            self._recover_upload(document_id)

    def _recover_upload(self, document_id: UUID) -> None:
        cutoff = datetime.now(timezone.utc) - timedelta(seconds=_STALE_SECONDS)
        with self.repository.document_lock(document_id) as locked:
            doc = locked.get()
            if doc is None or doc.status != "uploading" or doc.updated_at >= cutoff:
                return
            try:
                stored = self.object_store.stat_original(doc.bucket, doc.object_key)
                if stored == (doc.byte_size, doc.sha256):
                    locked.set_status("stored")
                    return
                if stored is not None:
                    self.object_store.delete_prefix(doc.bucket, f"documents/{doc.id}/")
            except STORAGE_ERRORS as error:
                logger.warning(
                    "Could not reconcile document %s (%s)",
                    document_id,
                    type(error).__name__,
                )
                return
            locked.set_status("failed")
