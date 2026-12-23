"""Private, workspace-scoped access to learning document originals."""

import asyncio
import codecs
import logging
import re
from collections.abc import Iterator
from datetime import datetime
from typing import Annotated, Literal
from urllib.parse import quote
from uuid import UUID

from fastapi import (
    APIRouter,
    Depends,
    Form,
    Header,
    HTTPException,
    Query,
    Request,
    Response,
    UploadFile,
    status,
)
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy.exc import SQLAlchemyError

from server.interfaces.http.dependencies.auth import Principal, WriteClaims
from server.modules.documents.repository import Document, OwnerDeleted
from server.modules.documents.service import (
    STORAGE_ERRORS,
    DocumentGone,
    OriginalNotStored,
    StudyDocumentService,
)
from server.modules.mind_maps.storage import MindMapStorage
from server.modules.permissions.identity import (
    AccessDeniedError,
    AuthenticatedPrincipal,
)
from server.modules.retrieval.repository import RagRepository

router = APIRouter(prefix="/api/v1/learning/documents", tags=["learning"])

_MARKDOWN_SUFFIXES = {".md", ".markdown", ".mdown", ".mkd"}
_PDF_HEADER = re.compile(rb"^%PDF-[0-9]\.[0-9](?:\s|$)")
_BINARY_CONTROLS = re.compile(rb"[\x00-\x08\x0b\x0e-\x1f\x7f]")
_BLOCK_SIZE = 64 * 1024
_MAX_BYTES = 64 * 1024 * 1024
_RANGE = re.compile(r"bytes=([0-9]{0,20})-([0-9]{0,20})", re.IGNORECASE)
_log = logging.getLogger(__name__)


class DocumentFormat(BaseModel):
    format: Literal["pdf", "markdown"]


class ProcessingInfo(BaseModel):
    status: Literal["queued", "processing", "failed", "ready"] = "queued"
    chunk_count: int = 0
    retrieval_ready: bool = False
    image_failures: int = 0
    error: str | None = None
    embedding_status: Literal["queued", "processing", "failed", "ready"] | None = None
    embedding_count: int = 0
    embedding_error: str | None = None


class DocumentInfo(BaseModel):
    id: UUID
    name: str
    format: Literal["pdf", "markdown"]
    bytes: int
    status: Literal["uploading", "stored", "failed"]
    created_at: datetime
    processing: ProcessingInfo | None = None

    @classmethod
    def from_record(cls, doc: Document, processing=None) -> "DocumentInfo":
        return cls(
            id=doc.id,
            name=doc.filename,
            format=doc.format,
            bytes=doc.byte_size,
            status=doc.status,
            created_at=doc.created_at,
            processing=processing,
        )


class DocumentList(BaseModel):
    items: list[DocumentInfo]


def _check_upload(file: UploadFile) -> tuple[str, DocumentFormat, int]:
    # Some clients include a local path. Only the display name is retained.
    name = (file.filename or "").replace("\\", "/").rsplit("/", 1)[-1]
    if len(name) > 255 or any(ord(ch) < 32 or ord(ch) == 127 for ch in name):
        raise HTTPException(422, "文件名过长或含有无效字符")
    stem, dot, extension = name.rpartition(".")
    suffix = dot + extension.lower()
    if not stem or (suffix != ".pdf" and suffix not in _MARKDOWN_SUFFIXES):
        raise HTTPException(
            status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            "学习文档仅支持 PDF 和 Markdown 格式",
        )

    size = file.file.seek(0, 2)
    if size > _MAX_BYTES:
        raise HTTPException(413, "单份学习文档最大为 64 MiB")
    file.file.seek(0)
    block = file.file.read(_BLOCK_SIZE)
    if not block:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "文件为空")

    is_pdf = _PDF_HEADER.match(block.lstrip(b" \t\r\n")) is not None
    if suffix == ".pdf":
        if not is_pdf:
            raise HTTPException(
                status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "无法识别 PDF 文件头"
            )
        tail = block
        if len(block) == _BLOCK_SIZE:
            file.file.seek(-_BLOCK_SIZE, 2)
            tail = file.file.read(_BLOCK_SIZE)
        if b"%%EOF" not in tail:
            raise HTTPException(
                status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                "PDF 文件缺少结束标记，请检查文件是否完整",
            )
        return name, DocumentFormat(format="pdf"), size

    if is_pdf:
        raise HTTPException(
            status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "文件内容为 PDF，请使用 .pdf 扩展名"
        )
    decoder = codecs.getincrementaldecoder("utf-8-sig")()
    try:
        while block:
            if _BINARY_CONTROLS.search(block):
                raise HTTPException(
                    status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                    "Markdown 文件含有二进制数据",
                )
            decoder.decode(block)
            block = file.file.read(_BLOCK_SIZE)
        decoder.decode(b"", final=True)
    except UnicodeDecodeError as error:
        raise HTTPException(
            status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "Markdown 文件须使用 UTF-8 编码"
        ) from error
    return name, DocumentFormat(format="markdown"), size


@router.post("/validate")
def validate_document(file: UploadFile, _claims: WriteClaims) -> DocumentFormat:
    """Validate without retaining the original, for older clients."""
    _, info, _ = _check_upload(file)
    return info


def _service(request: Request) -> Iterator[StudyDocumentService]:
    service = getattr(request.app.state, "study_documents", None)
    if service is None:
        raise HTTPException(503, "学习文档存储未配置，请配置 PostgreSQL 和 RustFS")
    try:
        yield service
    except AccessDeniedError:
        raise
    except OwnerDeleted as error:
        raise HTTPException(403, "账号已注销") from error
    except DocumentGone as error:
        raise HTTPException(404, "文档已删除") from error
    except (SQLAlchemyError, *STORAGE_ERRORS, OriginalNotStored) as error:
        _log.warning("Learning document storage unavailable (%s)", type(error).__name__)
        raise HTTPException(503, "学习文档存储暂时不可用，请稍后重试") from error


Service = Annotated[StudyDocumentService, Depends(_service)]
Workspace = Annotated[str, Query(min_length=1, max_length=128)]


def _owner(principal: AuthenticatedPrincipal, workspace_id: str) -> str:
    if "guest" in principal.roles:
        raise HTTPException(403, "请登录后使用学习文档")
    principal.require_workspace(workspace_id)
    return principal.user_id


def _infos(service, docs):
    ids = [doc.id for doc in docs if doc.status == "stored"]
    if not ids:
        return [DocumentInfo.from_record(doc) for doc in docs]
    jobs = service.ingestion.jobs if service.ingestion is not None else RagRepository(service.repository.engine)
    statuses = jobs.statuses(ids, include_embedding=service.embedding is not None)
    return [DocumentInfo.from_record(doc, ProcessingInfo(**statuses.get(doc.id, {}))
                                     if doc.status == "stored" else None) for doc in docs]


@router.post(
    "", response_model=DocumentInfo, status_code=201, responses={200: {}, 202: {}}
)
def upload_document(
    file: UploadFile,
    workspace_id: Annotated[str, Form(min_length=1, max_length=128)],
    principal: Principal,
    _claims: WriteClaims,
    service: Service,
    response: Response,
) -> DocumentInfo:
    owner = _owner(principal, workspace_id)
    name, info, size = _check_upload(file)
    doc, created = service.upload(
        owner, workspace_id, name, info.format, file.file, size
    )
    if not created:
        response.status_code = 202 if doc.status == "uploading" else 200
    return _infos(service, [doc])[0]


@router.get("")
def list_documents(
    workspace_id: Workspace, principal: Principal, service: Service
) -> DocumentList:
    docs = service.repository.list_documents(
        _owner(principal, workspace_id), workspace_id
    )
    return DocumentList(items=_infos(service, docs))


def _find_document(
    service: StudyDocumentService,
    principal: AuthenticatedPrincipal,
    workspace_id: str,
    document_id: UUID,
) -> Document:
    doc = service.repository.get(
        _owner(principal, workspace_id), workspace_id, document_id
    )
    if doc is None:
        raise HTTPException(404, "文档不存在")
    return doc


@router.get("/{document_id}")
def get_document(
    document_id: UUID, workspace_id: Workspace, principal: Principal, service: Service
) -> DocumentInfo:
    doc = _find_document(service, principal, workspace_id, document_id)
    return _infos(service, [doc])[0]


@router.post("/{document_id}/retry", status_code=202)
def retry_document(document_id: UUID, workspace_id: Workspace, principal: Principal,
                   _claims: WriteClaims, service: Service) -> DocumentInfo:
    doc = _find_document(service, principal, workspace_id, document_id)
    if service.ingestion is None:
        raise HTTPException(503, "后端尚未开启学习文档解析")
    if doc.status != "stored":
        raise HTTPException(409, "请等待原件保存完成")
    service.ingestion.jobs.retry(doc.id, reparse=False, retry_embeddings=service.embedding is not None)
    return _infos(service, [doc])[0]


@router.post("/{document_id}/retry-embedding", status_code=202)
def retry_document_embedding(document_id: UUID, workspace_id: Workspace, principal: Principal,
                             _claims: WriteClaims, service: Service) -> DocumentInfo:
    doc = _find_document(service, principal, workspace_id, document_id)
    if service.embedding is None:
        raise HTTPException(503, "后端尚未开启学习文档向量化")
    if doc.status != "stored":
        raise HTTPException(409, "请等待原件保存完成")
    service.embedding.jobs.retry(doc.id)
    return _infos(service, [doc])[0]


def _byte_range(value: str, size: int) -> tuple[int, int]:
    match = _RANGE.fullmatch(value.strip())
    if match and any(match.groups()):
        left, right = match.groups()
        if left:
            start, end = int(left), min(int(right), size - 1) if right else size - 1
        else:
            start, end = max(0, size - int(right)), size - 1
        if start <= end:
            return start, end
    raise HTTPException(
        416, "请求的字节范围无效", headers={"Content-Range": f"bytes */{size}"}
    )


class _OriginalResponse(StreamingResponse):
    def __init__(self, body, **kwargs):
        self.body_stream = body
        super().__init__(iter(lambda: body.read(_BLOCK_SIZE), b""), **kwargs)

    async def __call__(self, scope, receive, send):
        try:
            await super().__call__(scope, receive, send)
        finally:
            self.body_stream.close()


@router.get("/mind-maps/{map_id}/{disposition}", response_class=StreamingResponse)
async def open_mind_map(
    map_id: UUID, disposition: Literal["preview", "download"],
    request: Request, principal: Principal, service: Service,
) -> StreamingResponse:
    storage = MindMapStorage(service.repository.engine, service.object_store, service.bucket)
    location = await asyncio.to_thread(storage.session_for_owner, principal.user_id, map_id)
    if location is None:
        raise HTTPException(404, "思维导图不存在")
    principal.require_workspace(location["workspace_id"])
    context = await request.app.state.gateway.sessions.resolve(principal, location["session_id"])
    row = await asyncio.to_thread(storage.lookup, context, map_id)
    if row is None:
        raise HTTPException(404, "思维导图不存在")
    body = await asyncio.to_thread(service.object_store.open_original, row["bucket"], row["prefix"] + "map.png")
    filename = quote(row["title"] + "-知识点导图.png", safe="")
    mode = "attachment" if disposition == "download" else "inline"
    return _OriginalResponse(body, media_type="image/png", headers={
        "Cache-Control": "private, no-store",
        "X-Content-Type-Options": "nosniff",
        "Content-Disposition": f"{mode}; filename*=UTF-8''{filename}",
    })


@router.get("/{document_id}/content", response_class=StreamingResponse)
def open_document(
    document_id: UUID,
    workspace_id: Workspace,
    principal: Principal,
    service: Service,
    range_header: Annotated[str | None, Header(alias="Range")] = None,
) -> StreamingResponse:
    doc = _find_document(service, principal, workspace_id, document_id)
    if doc.status != "stored":
        raise HTTPException(409, "文档尚未保存完成")
    size = doc.byte_size
    headers = {
        "Cache-Control": "private, no-store",
        "X-Content-Type-Options": "nosniff",
        "Accept-Ranges": "bytes",
        "Content-Disposition": "inline; filename*=UTF-8''"
        + quote(doc.filename, safe=""),
    }
    request_range = None
    if range_header is not None:
        start, end = _byte_range(range_header, size)
        headers["Content-Range"] = f"bytes {start}-{end}/{size}"
        request_range = f"bytes={start}-{end}"
        size = end - start + 1
    headers["Content-Length"] = str(size)
    body = service.object_store.open_original(doc.bucket, doc.object_key, request_range)
    return _OriginalResponse(
        body,
        headers=headers,
        status_code=206 if request_range else 200,
        media_type="application/pdf" if doc.format == "pdf" else "text/markdown",
    )


@router.delete("/{document_id}", status_code=202, response_class=Response)
def delete_document(
    document_id: UUID,
    workspace_id: Workspace,
    principal: Principal,
    _claims: WriteClaims,
    service: Service,
) -> Response:
    service.repository.delete(
        _owner(principal, workspace_id), workspace_id, document_id
    )
    return Response(status_code=202)


@router.delete("", status_code=202, response_class=Response)
def clear_documents(
    workspace_id: Workspace,
    principal: Principal,
    _claims: WriteClaims,
    service: Service,
) -> Response:
    service.repository.clear(_owner(principal, workspace_id), workspace_id)
    return Response(status_code=202)
