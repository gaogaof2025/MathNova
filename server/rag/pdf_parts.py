"""Physical PDF page ranges and ordered assembly of MinerU's per-range output."""

from collections.abc import Callable, Iterable
from hashlib import sha256
from html import unescape
from io import BytesIO, StringIO
from pathlib import PurePosixPath
import re
from urllib.parse import unquote

from pypdf import PdfReader, PdfWriter
from pypdf.errors import PyPdfError

from .chunking import _FENCE
from .figures import _EXT, _IMAGE
from .mineru_client import MAX_BUNDLE, MAX_MARKDOWN, ParsedDocument, ParseError


def page_ranges(page_count: int, limit: int) -> list[tuple[int, int]]:
    """Return inclusive, one-based ranges; a page always belongs to exactly one part."""
    if page_count < 1 or limit < 1:
        raise ValueError("Page count and split limit must be positive")
    return [(first, min(first + limit - 1, page_count)) for first in range(1, page_count + 1, limit)]


_PDF_ERRORS = (PyPdfError, OSError, ValueError, KeyError, IndexError, TypeError, RecursionError, OverflowError)


class PdfSource:
    def __init__(self, source: bytes):
        self._source = source
        try:
            self._reader = PdfReader(BytesIO(source))
            if self._reader.is_encrypted and not self._reader.decrypt(""):
                raise ParseError("PDF 需要打开密码，请上传解除密码保护的副本")
            self.page_count = len(self._reader.pages)
            if not self.page_count:
                raise ParseError("PDF 不包含可解析的页面")
        except ParseError:
            raise
        except _PDF_ERRORS as error:
            raise ParseError("无法读取 PDF 页数，请检查文件是否完整或受密码保护") from error

    def extract(self, first_page: int, last_page: int) -> bytes:
        if not 1 <= first_page <= last_page <= self.page_count:
            raise ValueError("PDF page range is outside the source")
        if first_page == 1 and last_page == self.page_count and not self._reader.is_encrypted:
            return self._source
        try:
            writer = PdfWriter()
            # The page interval in pypdf is zero-based and end-exclusive.
            # Omit article threads, which may link unrelated pages into this range.
            writer.append(self._reader, pages=(first_page - 1, last_page),
                          import_outline=False, excluded_fields=["/B"])
            with BytesIO() as part:
                writer.write(part)
                if part.tell() > 200 * 1024**2:
                    raise ParseError(f"第 {first_page}–{last_page} 页超过 MinerU 文件大小限制，请拆成更小的 PDF 后重新导入")
                return part.getvalue()
        except ParseError:
            raise
        except _PDF_ERRORS as error:
            raise ParseError(f"无法提取 PDF 第 {first_page}–{last_page} 页，请检查原件") from error


_REFERENCE = re.compile(r'^ {0,3}\[([^\]\n]+)\]:\s*(?:<([^>\n]+)>|([^\s]+))')
_REFERENCE_USE = re.compile(r'(!?\[([^\]\n]*)\])(?:\[([^\]\n]*)\]|(?![\[(:]))')
_HTML_IMAGE = re.compile(r"""<img\b[^>]*?\s+src\s*=\s*(?:"([^"]+)"|'([^']+)'|([^\s>]+))""", re.I)


def _path(url):
    return PurePosixPath(unquote(unescape(url))).as_posix()


def _label(value):
    # CommonMark reference labels are case-insensitive and fold whitespace.
    return " ".join(value.split()).casefold()


def _outside_fences(lines):
    fence = None
    for i, line in enumerate(lines):
        if marker := _FENCE.match(line):
            if fence is None:
                fence = marker[1]
            elif marker[1][0] == fence[0] and len(marker[1]) >= len(fence) and line.strip() == marker[1]:
                fence = None
        elif fence is None:
            yield i, line


def _rewrite_images(line, names, labels):
    """Change only archive-local image destinations; preserve alt text and titles."""
    def rewrite(match, groups):
        group = next(n for n in groups if match[n] is not None)
        source = _path(match[group])
        name = names.get(source)
        if name is None:
            return match[0]
        start = match.start(group) - match.start()
        end = match.end(group) - match.start()
        return match[0][:start] + name + match[0][end:]

    definition = _REFERENCE.match(line)
    if definition:
        scoped = labels.get(_label(definition[1]))
        if scoped:
            line = _REFERENCE.sub(lambda m: rewrite(m, (2, 3)), line)
            line = line[:definition.start(1)] + scoped + line[definition.end(1):]
        return line

    def scope_reference(match):
        scoped = labels.get(_label(match[3] or match[2]))
        return match[1] + "[" + scoped + "]" if scoped else match[0]

    if labels:
        line = _REFERENCE_USE.sub(scope_reference, line)
    line = _IMAGE.sub(lambda m: rewrite(m, (2, 3)), line)
    return _HTML_IMAGE.sub(lambda m: rewrite(m, (1, 2, 3)), line)


class PartMerger:
    """Consume ranges in page order. Pass a sink to avoid retaining image bytes."""

    def __init__(self, save_image: Callable[[str, bytes], None] | None = None):
        self._save_image = save_image
        self._saved = set()
        self._images = {}
        self._pages = {}
        self._text = StringIO()
        self._text_bytes = 0
        self._image_bytes = 0
        self._line_count = 0
        self._last_page = 0

    def append(self, first: int, last: int, parsed: ParsedDocument):
        if first != self._last_page + 1 or last < first:
            raise ParseError("PDF 分片页码重复、缺失或顺序不正确")

        names = {}
        for path, data in parsed.images.items():
            ext = _EXT.get(PurePosixPath(path).suffix.lower())
            if ext is None:
                continue
            name = "images/" + sha256(data).hexdigest() + ext
            names[path] = name
            if name in self._saved:
                continue
            if self._save_image is not None:
                self._save_image(name, data)
            else:
                self._image_bytes += len(data)
                if self._image_bytes > MAX_BUNDLE:
                    raise ParseError("PDF 合并的图片超过内存限制")
                self._images[name] = data
            self._saved.add(name)

        self._last_page = last
        lines = parsed.markdown.splitlines()
        while lines and not lines[-1]:
            lines.pop()
        if not lines:
            return

        offset = self._line_count + 1 if self._line_count else 0
        if names:
            labels = {}
            for _, line in _outside_fences(lines):
                definition = _REFERENCE.match(line)
                if definition and _path(definition[2] or definition[3]) in names:
                    label = _label(definition[1])
                    if label not in labels:
                        labels[label] = f"mineru-p{first}-img{len(labels) + 1}"
            for i, line in _outside_fences(lines):
                lines[i] = _rewrite_images(line, names, labels)

        body = "\n".join(lines)
        separator = "\n\n" if self._line_count else ""
        self._text_bytes += len(separator) + len(body.encode("utf-8"))
        if self._text_bytes > MAX_MARKDOWN:
            raise ParseError("PDF 合并后的 Markdown 超过 64 MiB")
        self._text.write(separator)
        self._text.write(body)
        self._line_count = offset + len(lines)
        for line, page in parsed.pages.items():
            if 1 <= line <= len(lines) and 1 <= page <= last - first + 1:
                self._pages[offset + line] = first + page - 1

    def finish(self) -> ParsedDocument:
        if not self._last_page:
            raise ParseError("没有可合并的 PDF 分片")
        return ParsedDocument(self._text.getvalue(), self._images, self._pages)


def merge_parts(parts: Iterable[tuple[int, int, ParsedDocument]], save_image=None) -> ParsedDocument:
    merger = PartMerger(save_image)
    for first, last, parsed in parts:
        merger.append(first, last, parsed)
    return merger.finish()
