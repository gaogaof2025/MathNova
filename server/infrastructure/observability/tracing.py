"""Opt-in LangSmith run trees for the in-process Web tutor."""

from __future__ import annotations

import asyncio
import json
import os
import re
import time
import uuid
from collections.abc import Iterator, Mapping
from contextlib import asynccontextmanager, contextmanager, nullcontext
from contextvars import ContextVar
from datetime import datetime, timezone
from typing import Any

import langsmith
from dotenv import dotenv_values
from urllib3.util.retry import Retry

from server.infrastructure.logging.logger import get_logger


logger = get_logger("nlp_agent.langsmith")
_CURRENT: ContextVar[TraceRun | None] = ContextVar("langsmith_tutor_run", default=None)
_TEXT_LIMIT = 2_000
_ATTACHMENT_BLOCK = re.compile(r"(?:^|\r?\n)---附件---\r?\n")
_URL = re.compile(r"(?:https?://|data:)[^\s<>\x60]+", re.IGNORECASE)
_PROTOCOL = re.compile(r"<!--.*?(?:-->|$)", re.DOTALL)
_SECRET = re.compile(
    r"""\b(?:bearer\s+[\w.~/+=-]+|(?:api[_ -]?key|access[_ -]?token|"""
    r"""password|secret|authorization|cookie)\b["']?\s*[:=]\s*"""
    r"""(?:"[^"]*"|'[^']*'|[^\s,;]+)|(?:sk-|lsv2_|ghp_)[\w-]{8,}|"""
    r"""eyJ[\w-]+\.[\w-]+\.[\w-]+)""",
    re.IGNORECASE,
)


def _preview(text: str) -> str:
    text = _ATTACHMENT_BLOCK.split(text, maxsplit=1)[0]
    text = _URL.sub("[link]", text)
    text = _PROTOCOL.sub("", text)
    return _SECRET.sub("[redacted]", text).strip()[:_TEXT_LIMIT]


def _text_content(value: object) -> str:
    content = getattr(value, "content", value)
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(
            part["text"] for part in content
            if isinstance(part, dict) and part.get("type") == "text"
            and isinstance(part.get("text"), str)
        )
    return ""


def _status_for_error(error: BaseException) -> str:
    if isinstance(error, asyncio.CancelledError):
        return "cancelled"
    if isinstance(error, TimeoutError):
        return "timeout"
    if isinstance(error, PermissionError):
        return "denied"
    return "failed"


class TraceRun:
    def __init__(
        self, exporter: LangSmithExporter, name: str, run_type: str, *,
        metadata: dict[str, Any], parent: TraceRun | None = None,
        debug: bool = False,
    ) -> None:
        self.exporter = exporter
        self.parent = parent
        self.debug = debug if parent is None else parent.debug
        self.metadata = metadata.copy()
        self.turn_id = str(metadata["turn_id"]) if parent is None else parent.turn_id
        self.metadata.pop("session_id", None)
        self.status = "completed"
        self.error_kind: str | None = None
        self.inputs: dict[str, Any] = {}
        self.outputs: dict[str, Any] = {}
        self.started = time.perf_counter()
        self.started_at = datetime.now(timezone.utc)
        self.id = uuid.uuid4()
        self.trace_id = parent.trace_id if parent else self.id
        order = f"{self.started_at:%Y%m%dT%H%M%S%fZ}{self.id}"
        self.dotted_order = f"{parent.dotted_order}.{order}" if parent else order
        self.name = name
        self.run_type = run_type
        self.accepted = False
        self._finished = False
        self._response = ""

    def set_status(self, status: str, error_kind: str | None = None) -> None:
        self.status = status
        self.error_kind = error_kind

    def input_text(self, field: str, value: object) -> None:
        if self.debug and (text := _text_content(value)):
            self.inputs[field] = _preview(text)

    def allow_learning_preview(self, session_id: str, question: str) -> None:
        if self.parent is None and self.exporter.debug_session_id == session_id and session_id:
            self.debug = True
            self.metadata["debug"] = True
            self.input_text("question", question)

    def output_text(self, field: str, value: object) -> None:
        if self.debug and (text := _text_content(value)):
            self.outputs[field] = _preview(text)

    def question_from(self, messages: object) -> bool:
        if not self.debug or not isinstance(messages, (list, tuple)):
            return False
        for message in reversed(messages):
            if getattr(message, "type", None) == "human" and getattr(message, "id", None) == self.turn_id:
                self.input_text("question", message)
                return bool(self.inputs.get("question"))
        return False

    def append_response(self, chunk: object) -> None:
        if self.debug and len(self._response) < 2 * _TEXT_LIMIT:
            remaining = 2 * _TEXT_LIMIT - len(self._response)
            self._response += _text_content(chunk)[:remaining]

    def tool_arguments(self, name: str, arguments: Mapping[str, Any]) -> None:
        if not self.debug:
            return
        allowed_fields = {
            "search_learning_documents": ("query",),
            "academic_search": ("query",),
            "get_current_time": ("timezone",),
            "spawn_worker": ("agent_name", "join", "wait_mode", "quorum"),
        }
        preview = {}
        for key in allowed_fields.get(name, ()):
            value = arguments.get(key)
            if isinstance(value, str):
                preview[key] = _preview(value)
            elif isinstance(value, (bool, int)):
                preview[key] = value
        if preview:
            self.inputs["arguments"] = preview

    def tool_result(self, name: str, result: Any) -> None:
        self.metadata["attempts"] = result.attempts
        if not result.ok:
            kind = result.error.kind if result.error else "tool_error"
            self.set_status({"timeout": "timeout", "permission_denied": "denied"}.get(kind, "failed"), kind)
        if name == "search_learning_documents" and isinstance(result.output, dict):
            status = result.output.get("status")
            hits = result.output.get("hits")
            summary = {}
            if status in ("ok", "no_evidence", "unavailable", "ambiguous_book", "book_not_found"):
                summary["retrieval_status"] = status
            if isinstance(hits, list):
                summary["hit_count"] = len(hits)
            self.metadata.update(summary)
            if self.debug and summary:
                self.outputs["result"] = summary
        if not self.debug or not result.ok:
            return
        if name == "get_current_time":
            self.output_text("result", result.output)
        if name == "spawn_worker" and isinstance(result.output, str):
            try:
                output = json.loads(result.output)
            except json.JSONDecodeError:
                return
            if isinstance(output, dict) and output.get("status") == "started":
                self.outputs["result"] = {"status": "started", "join": output.get("join") is True}

    def usage(self, usage: Mapping[str, Any]) -> None:
        for key in ("input_tokens", "output_tokens", "total_tokens"):
            value = usage.get(key)
            if isinstance(value, int):
                self.metadata[key] = value

    def start(self) -> None:
        self.accepted = self.exporter.start(self)

    def finish(self) -> None:
        if not self.accepted or self._finished:
            return
        self._finished = True
        if self._response:
            self.output_text("response", self._response)
        self.metadata.update(status=self.status, duration_ms=round((time.perf_counter() - self.started) * 1000))
        if self.error_kind:
            self.metadata["error_kind"] = self.error_kind
        self.exporter.finish(self)


class LangSmithExporter:
    """Buffer starts and ends in order with a reserved slot for each end."""

    def __init__(
        self,
        client: Any,
        destination: str | langsmith.AgentAddress,
        debug_session_id: str = "",
        *,
        capacity: int = 512,
    ) -> None:
        self.client = client
        self._project_name = destination if isinstance(destination, str) else None
        self._agent_address = None if isinstance(destination, str) else destination
        self.debug_session_id = debug_session_id
        self.queue: asyncio.Queue[tuple[Any, dict[str, Any]]] = asyncio.Queue(maxsize=capacity)
        self._reserved = 0
        self._sender: asyncio.Task[None] | None = None
        self._closing = False
        self.dropped = 0
        self._reported_errors: set[str] = set()

    def start(self, run: TraceRun) -> bool:
        if self._closing or (run.parent is not None and not run.parent.accepted):
            return False
        if self.queue.qsize() + self._reserved + 2 > self.queue.maxsize:
            self.dropped += 1
            if self.dropped == 1:
                logger.warning("LangSmith trace queue is full")
            return False
        self._reserved += 1
        fields = {
            "id": run.id, "trace_id": run.trace_id, "dotted_order": run.dotted_order,
            "parent_run_id": run.parent.id if run.parent else None,
            "name": run.name, "run_type": run.run_type,
            "start_time": run.started_at, "inputs": run.inputs.copy(),
            "extra": {"metadata": {**run.metadata, "status": "running"}},
        }
        if self._agent_address is None:
            self.queue.put_nowait((self.client.create_run, {**fields, "project_name": self._project_name}))
        else:
            # Agent addresses need the batch endpoint for runs to land in the selected environment.
            self.queue.put_nowait((self.client.batch_ingest_runs, {"create": [{**fields, "address": self._agent_address}]}))
        if self._sender is None:
            self._sender = asyncio.create_task(self._send(), name="langsmith-trace-export")
        return True

    def finish(self, run: TraceRun) -> None:
        self._reserved -= 1
        if self._closing:
            return
        fields = {
            "trace_id": run.trace_id, "dotted_order": run.dotted_order,
            "parent_run_id": run.parent.id if run.parent else None,
            "end_time": datetime.now(timezone.utc),
            "inputs": run.inputs.copy(), "outputs": run.outputs.copy(),
            "error": (run.error_kind or run.status) if run.status != "completed" else None,
            "extra": {"metadata": run.metadata.copy()},
        }
        if self._agent_address is None:
            self.queue.put_nowait((self.client.update_run, {**fields, "run_id": run.id}))
        else:
            self.queue.put_nowait((self.client.batch_ingest_runs, {"update": [{**fields, "id": run.id}]}))

    async def _send(self) -> None:
        while True:
            method, fields = await self.queue.get()
            try:
                await asyncio.to_thread(method, **fields)
            except Exception as error:
                kind = type(error).__name__
                if kind not in self._reported_errors:
                    self._reported_errors.add(kind)
                    logger.warning("LangSmith trace export failed", error_type=kind)
            finally:
                self.queue.task_done()

    async def close(self) -> None:
        self._closing = True
        if self._sender is None:
            return
        try:
            await asyncio.wait_for(self.queue.join(), timeout=3)
        except TimeoutError:
            logger.warning("LangSmith trace drain timed out", pending=self.queue.qsize())
        finally:
            self._sender.cancel()
            await asyncio.gather(self._sender, return_exceptions=True)


_exporter: LangSmithExporter | None = None


@asynccontextmanager
async def web_langsmith(settings: Any):
    """Own the exporter for a local Web lifespan."""
    global _exporter
    if not settings.NLP_AGENT_LANGSMITH_ENABLED:
        yield
        return
    langsmith.configure(enabled=False)
    transport = settings.gateway_runtime.get("transport", "in_process")
    if transport != "in_process":
        logger.warning("LangSmith tutor tracing requires the in-process Web runtime")
        yield
        return
    dotenv = dotenv_values(settings.BASE_DIR / ".env")

    def setting(*keys: str) -> str | None:
        return next((value for key in keys if (value := os.environ.get(key) or dotenv.get(key))), None)

    key = setting("LANGSMITH_API_KEY", "LANGCHAIN_API_KEY")
    if not key:
        logger.warning("LangSmith tracing is enabled without an API key")
        yield
        return
    agent_id = (setting("LANGSMITH_AGENT_ID") or "").strip()
    environment = (setting("LANGSMITH_AGENT_ENVIRONMENT") or "").strip()
    if bool(agent_id) != bool(environment):
        logger.warning("LangSmith agent tracing requires both an agent ID and an environment")
        yield
        return
    try:
        destination = (
            langsmith.agent_address(agent_id, environment)
            if agent_id else setting("LANGSMITH_PROJECT", "LANGCHAIN_PROJECT") or "Nova"
        )
        client = langsmith.Client(
            api_key=key, api_url=setting("LANGSMITH_ENDPOINT", "LANGCHAIN_ENDPOINT"),
            workspace_id=setting("LANGSMITH_WORKSPACE_ID"),
            auto_batch_tracing=False, timeout_ms=2_500, omit_traced_runtime_info=True,
            retry_config=Retry(total=0), hide_inputs=False, hide_outputs=False,
            tracing_sampling_rate=1.0,
        )
    except Exception as error:
        logger.warning("Unable to initialize LangSmith tracing", error_type=type(error).__name__)
        yield
        return
    exporter = LangSmithExporter(
        client, destination,
        settings.NLP_AGENT_LANGSMITH_DEBUG_SESSION_ID.strip(),
    )
    _exporter = exporter
    try:
        yield
    finally:
        _exporter = None
        await exporter.close()


def current_trace() -> TraceRun | None:
    return _CURRENT.get()


def current_turn_trace() -> TraceRun | None:
    root = current_trace()
    while root is not None and root.parent is not None:
        root = root.parent
    return root


@contextmanager
def bind_trace(run: TraceRun | None) -> Iterator[None]:
    token = _CURRENT.set(run)
    try:
        yield
    finally:
        _CURRENT.reset(token)


@contextmanager
def _record(run: TraceRun, *, bind: bool = True) -> Iterator[TraceRun | None]:
    run.start()
    if not run.accepted:
        with bind_trace(None) if bind else nullcontext():
            yield None
        return
    with bind_trace(run) if bind else nullcontext():
        try:
            yield run
        except BaseException as error:
            if run.status == "completed":
                run.set_status(_status_for_error(error), type(error).__name__)
            raise
        finally:
            run.finish()


@contextmanager
def trace_turn(
    session_id: str, turn_id: str, question: str, *, mode: str, metadata_only: bool = False,
) -> Iterator[TraceRun | None]:
    if _exporter is None:
        yield None
        return
    debug = not metadata_only and bool(_exporter.debug_session_id) and session_id == _exporter.debug_session_id
    run = TraceRun(_exporter, "tutor.turn", "chain", debug=debug, metadata={
        "session_id": session_id, "turn_id": turn_id, "learning_mode": mode, "debug": debug,
    })
    run.input_text("question", question)
    with _record(run) as span:
        yield span


@contextmanager
def trace_span(
    name: str, *, run_type: str = "chain", bind: bool = True, **metadata: Any,
) -> Iterator[TraceRun | None]:
    parent = current_trace()
    if parent is None:
        yield None
        return
    metadata.update(turn_id=parent.turn_id, debug=parent.debug)
    run = TraceRun(parent.exporter, name, run_type, parent=parent, metadata=metadata)
    with _record(run, bind=bind) as span:
        yield span


@asynccontextmanager
async def async_trace_span(name: str, *, run_type: str = "chain", bind: bool = True, **metadata: Any):
    with trace_span(name, run_type=run_type, bind=bind, **metadata) as span:
        yield span
