"""Bounded JSON operations. The tutor response never supplies evidence."""

import asyncio
import json
import re
from datetime import date

from langchain_core.messages import HumanMessage, SystemMessage
from server.runtime.models.task_temperature import task_temperature
from server.infrastructure.observability.tracing import bind_trace
from server.runtime.agents.llm_factory import get_utility_llm
from server.runtime.prompts import global_prompt_runtime
from .schemas import policy
from .evidence import clear_request, verified

SIGNAL = re.compile(
    r"我|本人|记住|忘记|忘掉|忘变号|总错|常错|清空|重置|别记|不要记|清除|删除|以后|今后|每次|一直|总是|常常|年级|[初高][一二三]|教材|偏好|习惯|喜欢|希望|详细|简洁|精简|提示|推导|其他解法|多种解法|基础题|综合题|拓展题|总结|错因|举一反三|[几一二三四五六七八九十0-9]道|看不懂|不会|学过|考试|复习|remember|forget|prefer",
    re.I,
)


async def ask(name, payload, tokens, timeout=25):
    prompt = global_prompt_runtime.render("personalization." + name)
    with bind_trace(None):
        async with asyncio.timeout(timeout):
            response = await get_utility_llm().ainvoke(
                [
                    SystemMessage(content=prompt),
                    HumanMessage(content=json.dumps(payload, ensure_ascii=False)),
                ],
                response_format={"type": "json_object"},
                max_tokens=tokens,
                temperature=task_temperature({"extract": "personalization_extract", "recall_gate": "memory_recall_gate", "merge": "memory_merge", "reflect": "memory_reflection"}[name]),
                config={
                    "metadata": {"compression_internal": True, "model_role": "utility"}
                },
            )
    data = json.loads(response.content)
    if not isinstance(data, dict):
        raise ValueError("Expected a JSON object")
    return data


async def extract(student, answer, *, legacy=False):
    if not legacy and (clear := clear_request(student)):
        return [clear]
    if not SIGNAL.search(student):
        return []
    data = await ask(
        "extract",
        {
            "student": student[:6000],
            "answer": answer[:1600],
            "today": date.today().isoformat(),
            "legacy": legacy,
            "limit": policy.extraction_limit,
        },
        policy.extract_tokens,
    )
    return verified(data.get("items"), student)
