"""Background ingestion. Only published chunks are visible to future retrieval."""

import asyncio
from concurrent.futures import TimeoutError as FutureTimeout
from contextlib import closing
import hashlib
import io
import logging
import mimetypes
from threading import Event

import httpx

from .chunking import chunk_markdown
from .figures import describe, enhance
from .mineru_client import MinerU, ParsedDocument, ParseError
from .pdf_ingestion import PdfImport
from .repository import LostClaim, RagRepository


logger = logging.getLogger(__name__)


class Ingestion:
    def __init__(self, service, settings):
        self.service = service
        self.jobs = RagRepository(service.repository.engine)
        self.token = settings.NLP_AGENT_MINERU_API_TOKEN.get_secret_value().strip()
        self.captions = settings.NLP_AGENT_RAG_IMAGE_CAPTION_ENABLED
        self.pdf_pages_per_part = settings.NLP_AGENT_MINERU_MAX_PAGES_PER_PART

    def process(self, job, loop, interrupted):
        doc = job.doc
        store = self.service.object_store
        prefix = f"documents/{doc.id}/parsed/{job.id}/"

        def check():
            if interrupted.is_set():
                raise LostClaim()
            self.jobs.renew(job)

        def read(key):
            with closing(store.open_original(doc.bucket, key)) as body:
                return body.read()

        def write(key, data):
            with self.service.repository.document_lock(doc.id) as locked:
                check()
                if locked.get() is None:
                    raise LostClaim()
                checksum = hashlib.sha256(data).hexdigest()
                object_key = prefix + key
                if store.stat_original(doc.bucket, object_key) != (len(data), checksum):
                    mime = mimetypes.guess_type(key)[0] or "application/octet-stream"
                    store.put_original(doc.bucket, object_key, io.BytesIO(data), mime, checksum)

        def caption(key, data, context):
            check()
            name = "captions/" + key.split("/")[-1] + ".txt"
            if store.stat_original(doc.bucket, prefix + name):
                return read(prefix + name).decode()
            for _ in range(2):
                check()
                future = asyncio.run_coroutine_threadsafe(describe(job, key, data, context), loop)
                try:
                    note = future.result(timeout=90)
                except FutureTimeout:
                    future.cancel()
                except Exception as error:
                    logger.warning("RAG figure description failed for %s (%s)", doc.id, type(error).__name__)
                else:
                    if note:
                        write(name, note.encode())
                        return note
            return None

        try:
            check()
            if doc.format == "markdown":
                parsed = ParsedDocument(read(doc.object_key).decode("utf-8-sig"))
                raw = parsed.markdown
                markdown, failures = enhance(parsed, write, caption if self.captions else None)
                pages = parsed.pages
            else:
                with httpx.Client(timeout=httpx.Timeout(60, connect=10)) as client:
                    pdf = PdfImport(
                        self.jobs, job, MinerU(self.token, client), self.pdf_pages_per_part,
                        source=lambda: read(doc.object_key),
                        exists=lambda key: store.stat_original(doc.bucket, prefix + key) is not None,
                        read=lambda key: read(prefix + key), write=write, check=check,
                        caption=caption if self.captions else None,
                    ).advance()
                if pdf is None:
                    return
                raw, markdown, pages = pdf.raw, pdf.enhanced.markdown, pdf.enhanced.pages
                failures = pdf.image_failures
            write("parsed.md", raw.encode())
            write("enhanced.md", markdown.encode())
            chunks = chunk_markdown(markdown, pages)
            if not chunks:
                raise ParseError("文档没有可供分块的正文")
            check()
            from server.runtime.security.document_guard import approve_document, document_digest, document_verdict
            from server.runtime.security.rules import Verdict
            approved = set()
            for chunk in chunks:
                check()
                verdict = document_verdict(doc.filename, chunk.heading_path, chunk.content)
                safe = verdict == Verdict.CLEAR
                if verdict == Verdict.SUSPICIOUS:
                    request = approve_document(doc.filename, chunk.heading_path, chunk.content)
                    if loop is None:
                        safe = asyncio.run(request)
                    else:
                        future = asyncio.run_coroutine_threadsafe(request, loop)
                        try:
                            safe = future.result(timeout=35)
                        except Exception:
                            future.cancel()
                            safe = False
                digest = document_digest(doc.filename, chunk.heading_path, chunk.content)
                if safe:
                    approved.add(digest)
            check()
            self.jobs.publish(job, chunks, failures, approved=approved)
        except LostClaim:
            return
        except Exception as error:
            transient = not isinstance(error, (ParseError, UnicodeError))
            message = str(error) if isinstance(error, ParseError) else "文档处理失败，请检查后端日志并重试"
            logger.warning("RAG ingestion for %s failed (%s)", doc.id, type(error).__name__)
            try:
                self.jobs.failed(job, message, retry=transient and job.attempts < 3)
            except LostClaim:
                pass

    async def run(self, stop):
        loop = asyncio.get_running_loop()
        while not stop.is_set():
            try:
                from server.runtime.security.document_guard import approve_document
                pending = await asyncio.to_thread(self.jobs.pending_security)
                for row in pending:
                    if stop.is_set():
                        break
                    safe = await approve_document(row["filename"], row["heading_path"], row["content"])
                    await asyncio.to_thread(self.jobs.finish_security, row, safe)
                job = await asyncio.to_thread(self.jobs.claim)
                if job:
                    interrupted = Event()
                    work = asyncio.create_task(asyncio.to_thread(self.process, job, loop, interrupted))
                    try:
                        while not work.done():
                            await asyncio.wait({work}, timeout=10)
                            if stop.is_set():
                                interrupted.set()
                            elif not work.done():
                                try:
                                    await asyncio.to_thread(self.jobs.renew, job)
                                except LostClaim:
                                    interrupted.set()
                        await work
                    finally:
                        interrupted.set()
                    continue
            except Exception as error:
                logger.warning("RAG worker unavailable (%s)", type(error).__name__)
            try:
                await asyncio.wait_for(stop.wait(), timeout=4)
            except TimeoutError:
                pass
