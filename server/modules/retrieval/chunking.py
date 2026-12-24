"""Section-aware chunking with stable token budgets and source coordinates."""

from dataclasses import dataclass
from functools import cache
import re

import tiktoken


BODY_LIMIT = 464
OVERLAP = 48
MAXIMUM = BODY_LIMIT + OVERLAP
ENCODING = "cl100k_base"
_HEADING = re.compile(r"^ {0,3}(#{1,6})[ \t]+(.+?)\s*$")
_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
_SENTENCE = re.compile(r".+?(?:[。！？!?]+[”’」』）)]*|[.](?=\s|$)|$)\s*")
_TABLE_RULE = re.compile(r"^\s*\|?\s*:?-{3,}:?\s*(?:\|\s*:?-{3,}:?\s*)+\|?\s*$")
IMAGE_KEY = re.compile(r"\]\((images/[a-f0-9]{64}\.[a-z0-9]+)\)")


@cache
def tokenizer():
    return tiktoken.get_encoding(ENCODING)


def count(text):
    return len(tokenizer().encode_ordinary(text))


def _fits(text, budget):
    # Bound the BPE work on giant single-line tables or punctuation-free text.
    return len(text) <= budget * 8 and count(text) <= budget


@dataclass(frozen=True)
class Chunk:
    ordinal: int
    content: str
    token_count: int
    heading_path: list[str]
    line_start: int
    line_end: int
    page_start: int | None
    page_end: int | None
    images: list[str]


@dataclass(frozen=True)
class Unit:
    text: str
    first: int
    last: int
    overlap_ok: bool = False
    separator: str = "\n"


def _hard_parts(text, budget):
    """Cut at Unicode boundaries, preserving every character of a long unit."""
    position = 0
    while position < len(text):
        window = text[position:position + budget * 8]
        tokens = tokenizer().encode_ordinary(window)
        if len(tokens) <= budget:
            piece = window
        else:
            raw = tokenizer().decode_bytes(tokens[:budget])
            piece = raw.decode("utf-8", errors="ignore")
            # A word boundary near the end is preferable to half an English word.
            boundary = piece.rfind(" ", len(piece) * 3 // 4)
            if boundary > 0:
                piece = piece[:boundary + 1]
            while count(piece) > budget:
                piece = piece[:-1]
        yield piece
        position += len(piece)


def _table_units(header, rows, first, header_last):
    table = header
    start = first
    end = header_last
    for row, row_first, row_last in rows:
        if table != header and not _fits(table + "\n" + row, BODY_LIMIT):
            yield Unit(table, start, end)
            table = header
            start = row_first
        table += "\n" + row
        end = row_last
    yield Unit(table, start, end)


def _html_table(lines, first, last):
    # MinerU can emit a whole table on one line. Keep the original HTML in
    # enhanced.md; the retrieval representation repeats column labels per chunk.
    from bs4 import BeautifulSoup
    soup = BeautifulSoup("\n".join(lines[first - 1:last]), "html.parser")
    rows = []
    for tr in soup.select("tr"):
        cells = [cell.get_text(" ", strip=True).replace("|", "／") for cell in tr.find_all(["td", "th"], recursive=False)]
        if cells:
            rows.append(("| " + " | ".join(cells) + " |", len(cells)))
    if not rows:
        return [Unit("\n".join(lines[first-1:last]), first, last)]
    header, columns = rows[0]
    header += "\n|" + " --- |" * columns
    return _table_units(header, ((row, first, last) for row, _ in rows[1:]), first, last)


def _fenced_units(lines, first, last, marker):
    original = "\n".join(lines[first-1:last])
    opening = lines[first-1]
    if _fits(original, BODY_LIMIT) or len(opening) > 100 or len(marker) > 32:
        yield Unit(original, first, last)
        return
    closed = lines[last-1].strip().startswith(marker) and last > first
    body_end = last - 1 if closed else last
    reserve = count(opening + "\n\n" + marker) + 8
    if reserve >= BODY_LIMIT - 16:
        yield Unit(original, first, last)
        return
    body = []
    start = first
    end = first
    for line_number in range(first + 1, body_end + 1):
        line = lines[line_number-1]
        pieces = (line,) if _fits(line, BODY_LIMIT - reserve) else _hard_parts(line, BODY_LIMIT - reserve)
        for piece in pieces:
            if body and not _fits("\n".join([opening, *body, piece, marker]), BODY_LIMIT):
                yield Unit("\n".join([opening, *body, marker]), start, end)
                body = []
                start = line_number
            body.append(piece)
            end = line_number
    yield Unit("\n".join([opening, *body, marker]), start, last)


def _sections(lines):
    path = []
    units = []
    i = 0
    while i < len(lines):
        line = lines[i]
        first = i + 1
        i += 1
        if not line.strip():
            continue
        match = _HEADING.match(line)
        underline = i < len(lines) and re.fullmatch(r" {0,3}(=+|-+)\s*", lines[i])
        if match or underline:
            if units:
                yield [name for _, name in path], units
            units = []
            if match:
                level, title = len(match[1]), re.sub(r"\s+#+\s*$", "", match[2])
            else:
                level, title = (1 if underline[1][0] == "=" else 2), line.strip()
                i += 1
            path = [(n, name) for n, name in path if n < level]
            path.append((level, title))
            continue
        fence = _FENCE.match(line)
        equation = line.strip() == "$$"
        if fence or equation:
            marker = fence[1] if fence else "$$"
            while i < len(lines):
                closing = lines[i].strip()
                i += 1
                if closing == marker or (fence and len(closing) >= len(marker)
                                          and set(closing) == {marker[0]}):
                    break
            units.extend(_fenced_units(lines, first, i, marker))
            continue
        if re.match(r"\s*<table\b", line, re.I):
            while i < len(lines) and "</table>" not in lines[i-1].lower():
                i += 1
            units.extend(_html_table(lines, first, i))
            continue
        if "|" in line and i < len(lines) and _TABLE_RULE.match(lines[i]):
            header = line + "\n" + lines[i]
            i += 1
            rows = []
            while i < len(lines) and "|" in lines[i] and lines[i].strip():
                rows.append((lines[i], i + 1, i + 1))
                i += 1
            units.extend(_table_units(header, rows, first, first + 1))
            continue
        # Split prose into whole sentences so overlap never crosses a heading.
        separator = "\n\n" if first > 1 and not lines[first - 2].strip() else "\n"
        for sentence in _SENTENCE.finditer(line):
            units.append(Unit(sentence[0], first, first, True, separator))
            separator = ""
    if units:
        yield [name for _, name in path], units


def _join(units):
    return units[0].text + "".join(u.separator + u.text for u in units[1:])


def chunk_markdown(markdown: str, pages: dict[int, int] | None = None) -> list[Chunk]:
    """Line numbers refer to the enhanced Markdown artifact; pages are one-based."""
    chunks = []
    pages = pages or {}

    def emit(path, group):
        content = _join(group)
        if not content.strip():
            return
        first, last = group[0].first, group[-1].last
        known = [pages[n] for n in range(first, last + 1) if n in pages]
        chunks.append(Chunk(len(chunks), content, count(content), path.copy(), first, last,
                            min(known, default=None), max(known, default=None),
                            list(dict.fromkeys(IMAGE_KEY.findall(content)))))

    for path, units in _sections(markdown.splitlines()):
        body: list[Unit] = []
        overlap: list[Unit] = []
        for unit in units:
            oversized = not _fits(unit.text, BODY_LIMIT)
            pieces = _hard_parts(unit.text, BODY_LIMIT) if oversized else (unit.text,)
            for piece in pieces:
                item = Unit(piece, unit.first, unit.last, unit.overlap_ok and not oversized, unit.separator)
                if body and count(_join([*body, item])) > BODY_LIMIT:
                    emit(path, [*overlap, *body])
                    overlap = []
                    for previous in reversed(body):
                        if not previous.overlap_ok or count(_join([previous, *overlap])) > OVERLAP:
                            break
                        overlap.insert(0, previous)
                    body = []
                body.append(item)
                # 分开计算正文与重叠，并检查拼接后的实际 Token 数。
                while overlap and count(_join([*overlap, *body])) > MAXIMUM:
                    overlap.pop(0)
        if body:
            emit(path, [*overlap, *body])
    return chunks
