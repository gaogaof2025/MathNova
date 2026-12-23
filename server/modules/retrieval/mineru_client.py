"""MinerU batch API and bounded in-memory reading of its Markdown export."""

import io
import json
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from urllib.parse import quote, urlsplit
from zipfile import BadZipFile, ZipFile

API = "https://mineru.net/api/v4"
MAX_BUNDLE = 256 * 1024**2
MAX_MARKDOWN = 64 * 1024**2
IMAGE_TYPES = {".png", ".jpg", ".jpeg", ".webp", ".gif"}


class ParseError(ValueError):
    """A user-facing, credential-free error for a document that needs attention."""


class MinerUBatchFailed(ParseError):
    """The current MinerU batch cannot produce a usable export."""


@dataclass
class ParsedDocument:
    markdown: str
    images: dict[str, bytes] = field(default_factory=dict)
    pages: dict[int, int] = field(default_factory=dict)


def _https(url):
    if not isinstance(url, str) or urlsplit(url).scheme != "https":
        raise ParseError("MinerU 未返回有效的 HTTPS 文件地址")
    return url


class MinerU:
    def __init__(self, token, client):
        self.token = token
        self.client = client

    def request(self, method, path, **kwargs):
        if not self.token:
            raise ParseError("PDF 解析需要在后端配置 NLP_AGENT_MINERU_API_TOKEN")
        response = self.client.request(method, API + path,
                                       headers={"Authorization": "Bearer " + self.token}, **kwargs)
        if response.status_code in (401, 403):
            raise ParseError("请检查 MinerU API Token 是否有效")
        response.raise_for_status()
        payload = response.json()
        if payload.get("code") != 0:
            raise ParseError("MinerU 拒绝了解析请求，请检查 Token、PDF 页数及服务额度")
        return payload["data"]

    def submit(self, filename, version_id, source):
        data = self.request("POST", "/file-urls/batch", json={
            "files": [{"name": filename, "data_id": str(version_id), "is_ocr": True}],
            "model_version": "vlm", "language": "ch", "enable_formula": True, "enable_table": True,
        })
        # Signed object requests must never carry our MinerU authorization header.
        self.client.put(_https(data["file_urls"][0]), content=source).raise_for_status()
        return data["batch_id"]

    def result(self, batch_id, version_id):
        data = self.request("GET", "/extract-results/batch/" + quote(batch_id, safe=""))
        rows = data.get("extract_result", [])
        row = next((r for r in rows if r.get("data_id") == str(version_id)), None)
        if not row and len(rows) == 1 and not rows[0].get("data_id"):
            row = rows[0]  # Exactly one file was submitted in this batch.
        if not row:
            return None
        if row.get("state") == "failed":
            raise MinerUBatchFailed("MinerU 未能解析这份 PDF，请检查原件后重试")
        if row.get("state") != "done":
            return None
        with self.client.stream("GET", _https(row["full_zip_url"])) as response:
            response.raise_for_status()
            data = io.BytesIO()
            for block in response.iter_bytes(64 * 1024):
                if data.tell() + len(block) > MAX_BUNDLE:
                    raise ParseError("PDF 解析结果超过 256 MiB")
                data.write(block)
            return data.getvalue()


def _page_map(markdown, items):
    """Match complete Markdown lines in reading order. Never guess unseen pages."""
    anchors = []
    for block in items:
        if not isinstance(block, dict) or not isinstance(block.get("page_idx"), int):
            continue
        content = block.get("text") or block.get("img_path")
        if isinstance(content, str) and content.strip():
            for line in content.splitlines():
                anchors.append((line.strip(), block["page_idx"] + 1))
    positions = {}
    for index, (value, page) in enumerate(anchors):
        positions.setdefault(value, []).append((index, page))
    from bisect import bisect_left
    after = 0
    pages = {}
    for line_no, line in enumerate(markdown.splitlines(), 1):
        value = line.strip().lstrip("#").strip()
        entries = positions.get(value)
        if not entries and value.startswith("![") and "](" in value:
            entries = positions.get(value.partition("](")[2].rstrip(")"))
        if entries:
            i = bisect_left(entries, (after, 0))
            if i < len(entries):
                index, pages[line_no] = entries[i]
                after = index + 1
    return pages


def unpack_pdf(bundle, filename):
    try:
        with ZipFile(io.BytesIO(bundle)) as archive:
            files = {}
            for member in archive.infolist():
                path = PurePosixPath(member.filename)
                if member.is_dir() or path.is_absolute() or ".." in path.parts or "\\" in member.filename:
                    continue
                files[path] = member
            if len(files) > 20_000 or sum(m.file_size for m in files.values()) > MAX_BUNDLE:
                raise ParseError("PDF 解压结果过大")
            candidates = [p for p in files if p.suffix.lower() == ".md"]
            preferred = [p for p in candidates if p.name == "full.md"]
            preferred = preferred or [p for p in candidates if p.stem == PurePosixPath(filename).stem]
            matches = preferred or candidates
            if len(matches) != 1 or files[matches[0]].file_size > MAX_MARKDOWN:
                raise ParseError("MinerU 结果中找不到唯一且可读取的 Markdown 正文")
            main = matches[0]
            markdown = archive.read(files[main]).decode("utf-8-sig")
            images = {p.relative_to(main.parent).as_posix(): archive.read(m)
                      for p, m in files.items() if p.is_relative_to(main.parent)
                      and p.suffix.lower() in IMAGE_TYPES}
            pages = {}
            lists = [p for p in files if p.parent == main.parent and p.name.endswith("_content_list.json")]
            if len(lists) == 1:
                items = json.loads(archive.read(files[lists[0]]))
                if isinstance(items, list):
                    pages = _page_map(markdown, items)
            return ParsedDocument(markdown, images, pages)
    except (BadZipFile, UnicodeError, json.JSONDecodeError) as error:
        raise ParseError("MinerU 返回的解析文件损坏或编码无效") from error
