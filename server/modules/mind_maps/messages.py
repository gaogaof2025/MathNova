"""Append previews only for successful artifacts created by the current turn."""

import re
from urllib.parse import quote
from uuid import UUID

from langchain_core.messages import AIMessage, ToolMessage

from server.modules.mind_maps.storage import map_url


MIND_MAP_TOOL = "generate_mind_map"
_UNVERIFIED_MAP_LINK = re.compile(
    r"!?\[([^\]\n]*)\]\(/api/v1/learning/documents/mind-maps/[^\s)]*\)"
)


def _label(value):
    return re.sub(r"([\\\[\]`*_<>])", r"\\\1", " ".join(value.split())[:240])


def attach_mind_maps(response: AIMessage, messages, turn_id: str) -> AIMessage:
    if not isinstance(response.content, str):
        return response
    found = {}
    for message in messages:
        if (isinstance(message, ToolMessage) and message.name == MIND_MAP_TOOL
                and message.additional_kwargs.get("mind_map_turn_id") == turn_id):
            output = (message.artifact or {}).get("output")
            if isinstance(output, dict) and output.get("status") == "ok":
                try:
                    found[UUID(output["map_id"])] = output
                except (KeyError, ValueError, TypeError, AttributeError):
                    continue
    body = _UNVERIFIED_MAP_LINK.sub(r"\1", response.content)
    for map_id, item in found.items():
        title = _label(item["title"])
        body += f"\n\n![{title} · 知识点导图]({map_url(map_id)})\n\n"
        body += f"[下载高清 PNG]({map_url(map_id, download=True)})"
        references = []
        for source in item["sources"]:
            source_kind = "教材" if source["kind"] == "textbook" else "网页"
            label = _label(source["label"])
            url = quote(source["url"], safe=":/?&=#%+;@,~-_.")
            references.append(f"- {source['number']}. {source_kind} · [{label}]({url})")
        body += "\n\n" + "\n".join(references)
    return response if body == response.content else response.model_copy(update={"content": body})
