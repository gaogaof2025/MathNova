"""Resolve current-turn evidence markers to same-origin document links."""

import re
from urllib.parse import quote
from uuid import UUID

from langchain_core.messages import AIMessage, ToolMessage


TOOL_NAME = "search_learning_documents"
EVIDENCE_TURN = "learning_document_evidence_turn"
_MARKER = re.compile(r"\[\[教材:([^\]\r\n]{0,80})\]\]")
_DOCUMENT_LINK = re.compile(r"\[([^\]\n]*)\]\(/api/v1/learning/documents/[^\s)]*\)")


def clear_old_evidence(messages, turn_id):
    updated = []
    replacements = []
    for message in messages:
        if (isinstance(message, ToolMessage) and message.name == TOOL_NAME
                and message.additional_kwargs.get(EVIDENCE_TURN) != turn_id
                and message.artifact is not None):
            message = message.model_copy(update={
                "content": "上一轮教材检索已结束。需要原文时请在本轮重新检索。",
                "artifact": None,
            })
            replacements.append(message)
        updated.append(message)
    return updated, replacements


def resolve_citations(response: AIMessage, messages, turn_id: str, workspace_id: str) -> AIMessage:
    if not isinstance(response.content, str):
        return response
    if "[[教材:" not in response.content and not _DOCUMENT_LINK.search(response.content):
        return response
    hits = {}
    for message in messages:
        if (isinstance(message, ToolMessage) and message.name == TOOL_NAME
                and message.additional_kwargs.get(EVIDENCE_TURN) == turn_id):
            output = (message.artifact or {}).get("output")
            if isinstance(output, dict) and output.get("status") == "ok":
                hits.update({hit["id"]: hit for hit in output["hits"]})

    def render(match):
        hit = hits.get(match[1])
        if hit is None:
            return ""
        document_id = UUID(hit["document_id"])
        url = f"/api/v1/learning/documents/{document_id}/content?workspace_id={quote(workspace_id, safe='')}"
        location = " / ".join(hit["heading_path"])
        page = hit["page_start"]
        if hit["format"] == "pdf" and page:
            end = hit["page_end"]
            location = f"{location} · " if location else ""
            location += f"第 {page}–{end} 页" if end and end != page else f"第 {page} 页"
            url += f"#page={page}"
        label = " · ".join(part for part in (hit["filename"], location) if part)
        label = " ".join(label.split())[:240]
        label = re.sub(r"([\\\[\]`*_<>])", r"\\\1", label)
        return f"[{label}]({url})"

    content = _MARKER.sub(render, _DOCUMENT_LINK.sub(r"\1", response.content))
    return response.model_copy(update={"content": content})
