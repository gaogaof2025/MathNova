"""Advance one PDF import and assemble completed MinerU exports in page order."""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import PurePosixPath
import re
from uuid import uuid5

from .figures import enhance
from .mineru_client import MinerUBatchFailed, ParseError, ParsedDocument, unpack_pdf
from .pdf_parts import PartMerger, PdfSource, page_ranges


@dataclass
class PreparedPdf:
    raw: str
    enhanced: ParsedDocument
    image_failures: int


class PdfImport:
    def __init__(self, jobs, job, parser, limit, *, source, exists, read, write, check, caption):
        self.jobs = jobs
        self.job = job
        self.parser = parser
        self.limit = limit
        self.source = source
        self.exists = exists
        self.read = read
        self.write = write
        self.check = check
        self.caption = caption
        self.pdf = None

    def _source(self):
        if self.pdf is None:
            self.pdf = PdfSource(self.source())
        return self.pdf

    def _poll(self, batch_id, started_at, data_id, filename, *, part_ordinal=None):
        try:
            if datetime.now(timezone.utc) - started_at > timedelta(hours=6):
                raise MinerUBatchFailed("MinerU 解析超时，请重试")
            result = self.parser.result(batch_id, data_id)
        except MinerUBatchFailed:
            self.jobs.discard_batch(self.job, part_ordinal=part_ordinal)
            raise
        if result is None:
            self.jobs.pending(self.job)
            return None
        try:
            parsed = unpack_pdf(result, filename)
        except ParseError:
            self.jobs.discard_batch(self.job, part_ordinal=part_ordinal)
            raise
        return result, parsed

    def _single(self, parsed):
        enhanced, failures = enhance(parsed, self.write, self.caption)
        return PreparedPdf(parsed.markdown, ParsedDocument(enhanced, pages=parsed.pages), failures)

    def advance(self):
        # Old completed exports and in-flight full-file batches remain usable.
        name = self.job.doc.filename
        if self.exists("mineru.zip"):
            try:
                parsed = unpack_pdf(self.read("mineru.zip"), name)
            except ParseError:
                pass
            else:
                return self._single(parsed)
        if self.job.batch_id:
            result = self._poll(self.job.batch_id, self.job.batch_started_at, self.job.id, name)
            if result is None:
                return None
            bundle, parsed = result
            self.write("mineru.zip", bundle)
            return self._single(parsed)

        parts = self.jobs.pdf_parts(self.job)
        if not parts:
            pdf = self._source()
            if pdf.page_count <= self.limit:
                batch = self.parser.submit(name, self.job.id, pdf.extract(1, pdf.page_count))
                self.jobs.submitted(self.job, batch)
                return None
            parts = self.jobs.plan_pdf_parts(self.job, page_ranges(pdf.page_count, self.limit))

        for part in parts:
            if part.completed:
                continue
            self.check()
            try:
                if not self._advance_part(part):
                    return None
            except ParseError as error:
                raise ParseError(f"第 {part.page_start}–{part.page_end} 页：{error}") from error
        return self._assemble(parts)

    def _part_name(self, part):
        return f"{PurePosixPath(self.job.doc.filename).stem[:80]}-p{part.page_start}-{part.page_end}.pdf"

    def _advance_part(self, part):
        data_id = uuid5(self.job.id, f"pdf-pages-{part.page_start}-{part.page_end}")
        filename = self._part_name(part)
        # A worker may have written a verified ZIP just before losing its lease.
        if self.exists(part.cache_key):
            try:
                unpack_pdf(self.read(part.cache_key), filename)
            except ParseError:
                pass
            else:
                self.jobs.part_completed(self.job, part.ordinal)
                return True
        if not part.batch_id:
            data = self._source().extract(part.page_start, part.page_end)
            self.check()
            batch = self.parser.submit(filename, data_id, data)
            self.jobs.part_submitted(self.job, part.ordinal, batch)
            return False
        result = self._poll(part.batch_id, part.batch_started_at, data_id, filename, part_ordinal=part.ordinal)
        if result is None:
            return False
        bundle, _ = result
        self.write(part.cache_key, bundle)
        self.jobs.part_completed(self.job, part.ordinal)
        return True

    def _assemble(self, parts):
        saved = set()
        failures = set()

        def save_image(key, data):
            if key not in saved:
                self.write(key, data)
                saved.add(key)

        def caption(key, data, context):
            if key not in failures:
                note = self.caption(key, data, context)
                if note:
                    return note
                failures.add(key)
            return None

        raw = PartMerger(save_image)
        enriched = PartMerger(save_image) if self.caption else None
        for part in parts:
            self.check()
            if not self.exists(part.cache_key):
                self.jobs.reset_part(self.job, part.ordinal)
                return None
            try:
                parsed = unpack_pdf(self.read(part.cache_key), self._part_name(part))
            except ParseError:
                self.jobs.reset_part(self.job, part.ordinal)
                return None
            raw.append(part.page_start, part.page_end, parsed)
            if enriched is not None:
                markdown, _ = enhance(parsed, save_image, caption)
                parsed.markdown = markdown
                enriched.append(part.page_start, part.page_end, parsed)
        book = raw.finish()
        if enriched is not None:
            result = enriched.finish()
        elif re.search(r"\]\(<?data:", book.markdown, re.I):
            # Match the single-PDF path for inline images even with captions off.
            markdown, _ = enhance(book, save_image)
            result = ParsedDocument(markdown, pages=book.pages)
        else:
            result = book
        return PreparedPdf(book.markdown, result, len(failures))
