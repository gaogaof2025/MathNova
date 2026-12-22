"""Build document storage from backend settings and own its maintenance lifecycle."""

import asyncio
import logging
from contextlib import asynccontextmanager

from botocore.exceptions import BotoCoreError
from sqlalchemy.exc import ArgumentError

from server.study_documents.account_cleanup import drain_account_cleanup
from server.study_documents.object_store import S3DocumentStore
from server.study_documents.repository import DocumentRepository
from server.study_documents.service import StudyDocumentService


logger = logging.getLogger(__name__)


def build_service(settings) -> StudyDocumentService | None:
    dsn = settings.NLP_AGENT_RAG_DATABASE_URL.get_secret_value().strip()
    if not (dsn and settings.NLP_AGENT_RUSTFS_ACCESS_KEY
            and settings.NLP_AGENT_RUSTFS_SECRET_KEY.get_secret_value()
            and settings.NLP_AGENT_RUSTFS_ENDPOINT.strip() and settings.NLP_AGENT_RUSTFS_BUCKET.strip()):
        return None
    repository = DocumentRepository(dsn)
    try:
        store = S3DocumentStore.from_settings(settings)
    except Exception:
        repository.close()
        raise
    service = StudyDocumentService(repository, store, settings.NLP_AGENT_RUSTFS_BUCKET.strip())
    if settings.NLP_AGENT_RAG_INGESTION_ENABLED:
        from server.rag.pipeline import Ingestion
        service.ingestion = Ingestion(service, settings)
        if settings.NLP_AGENT_RAG_EMBEDDING_ENABLED:
            from server.rag.embeddings import EmbeddingWorker
            key = settings.NLP_AGENT_RAG_EMBEDDING_API_KEY.get_secret_value().strip() or settings.QWEN_API_KEY
            service.embedding = EmbeddingWorker(repository.engine, key)
    return service


async def _maintain(service, session_factory, stop) -> None:
    while not stop.is_set():
        if session_factory is not None:
            try:
                await drain_account_cleanup(session_factory, service.repository)
            except Exception as error:
                logger.warning("Document account cleanup unavailable (%s)", type(error).__name__)
        try:
            await asyncio.to_thread(service.maintain_once)
        except Exception as error:
            logger.warning("Document maintenance unavailable (%s)", type(error).__name__)
        try:
            await asyncio.wait_for(stop.wait(), timeout=10)
        except TimeoutError:
            pass


async def _backfill_search(repository, stop):
    from server.rag.search_repository import SearchRepository

    search = SearchRepository(repository.engine)
    while not stop.is_set():
        try:
            if await asyncio.to_thread(search.backfill):
                continue
        except Exception as error:
            logger.warning("Learning document text search indexing unavailable (%s)", type(error).__name__)
        try:
            await asyncio.wait_for(stop.wait(), timeout=10)
        except TimeoutError:
            pass


@asynccontextmanager
async def document_storage_lifespan(app, settings, session_factory):
    try:
        service = build_service(settings)
    except (ArgumentError, ValueError, BotoCoreError) as error:
        # A malformed storage endpoint/DSN should only disable the document routes.
        logger.error("Check learning document PostgreSQL and RustFS settings (%s)", type(error).__name__)
        service = None
    app.state.study_documents = service
    if service is None:
        yield
        return
    from server.rag.mind_map_storage import MindMapStorage

    gateway = getattr(app.state, "gateway", None)
    if gateway is not None and settings.NLP_AGENT_RAG_RETRIEVAL_ENABLED:
        gateway.mind_map_storage = MindMapStorage(service.repository.engine, service.object_store, service.bucket)
    stop = asyncio.Event()
    task = asyncio.create_task(_maintain(service, session_factory, stop), name="study-document-cleanup")
    workers = [task]
    if settings.NLP_AGENT_RAG_RETRIEVAL_ENABLED:
        workers.append(asyncio.create_task(_backfill_search(service.repository, stop),
                                           name="study-document-text-search"))
    if service.ingestion is not None:
        workers.append(asyncio.create_task(service.ingestion.run(stop), name="study-document-ingestion"))
    if service.embedding is not None:
        workers.append(asyncio.create_task(service.embedding.run(stop), name="study-document-embedding"))
    try:
        yield
    finally:
        stop.set()
        try:
            await asyncio.gather(*workers)
        finally:
            app.state.study_documents = None
            if gateway is not None:
                gateway.mind_map_storage = None
            service.object_store.close()
            service.repository.close()
