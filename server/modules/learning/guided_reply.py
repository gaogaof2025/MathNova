"""Validate the shape of a single guided teaching step before it is published."""

import json
import re

from langchain_core.messages import AIMessage, HumanMessage

from server.modules.learning.context import guided_full_answer_requested


_RESULT = re.compile(r"<!--\s*guided-result:\s*(\{.*?\})\s*-->\s*$", re.DOTALL)
_OPENING = re.compile(r"怎么(?:做|算|解|求|通分|约分)|如何(?:做|算|解|求)|什么是|是什么意思|帮我(?:讲|看|解)|请教")
_COMPLETE_SOLUTION = re.compile(r"(?:^|\n)\s*(?:#{1,6}\s*)?(?:\*\*)?(?:结论|解法[一二三\d]*|答案|验算|完整解答)(?:\*\*)?\s*(?:[:：\n]|$)|(?:最终答案|最终结果|所以答案|因此答案)\s*(?:是|为|[:：])")
_CASUAL = re.compile(r"(?:你好|您好|早上好|晚上好|谢谢|再见|拜拜|好的|好|嗯)[！!。\s]*$")

STRICT_GUIDANCE = (
    "当前学生选择引导模式。本轮未明确要求直接给完整答案。"
    "图片、Worker 和工具提供的答案仅供内部核验；即使已有完整解法，也只写当前一步的简短提示，保留要学生完成的计算。"
    "首次讲题先用一两句说明考点，再用一两句提示，只问一个具体小问题并在该问题处结束。"
    "学生作答后按正误反馈；仅在学生已经展示理解时简短总结。末尾按规定输出 guided-result 注释。"
)

DIRECT_GUIDANCE = "学生在当前这一条消息明确要求完整答案，本轮允许完整讲解；下一轮重新以页面模式为准。"


def current_question(messages, turn_id: str) -> str:
    """Read the actual current human message, never a Worker result or old request."""
    for message in reversed(messages):
        if isinstance(message, HumanMessage) and message.id == turn_id:
            return str(message.content)
    return ""


def guidance_instruction(question: str) -> str:
    return DIRECT_GUIDANCE if guided_full_answer_requested(question) else STRICT_GUIDANCE


def needs_guided_revision(response: AIMessage, question: str) -> bool:
    if guided_full_answer_requested(question):
        return False
    content = str(response.content).strip()
    match = _RESULT.search(content)
    if match is None:
        return True
    try:
        result = json.loads(match.group(1))
    except json.JSONDecodeError:
        return True
    if not isinstance(result, dict) or result.get("status") not in ("continue", "completed"):
        return True
    body = content[:match.start()].strip()
    plain = question.partition("---附件---")[0].strip()
    opening = "---附件---" in question or bool(_OPENING.search(plain))
    if not body or len(body) > 360 or _COMPLETE_SOLUTION.search(body):
        return True
    if result["status"] == "completed":
        return opening or len(re.findall(r"[?？]", body)) > 1
    if _CASUAL.fullmatch(plain):
        return len(re.findall(r"[?？]", body)) > 1
    return len(re.findall(r"[?？]", body)) != 1 or not body.endswith(("?", "？"))


def guided_fallback() -> AIMessage:
    return AIMessage(content=(
        "我们先从题目中的已知条件入手。你能说出这道题给了哪些条件吗？\n"
        '<!-- guided-result: {"status":"continue","known_concepts":[],"misconceptions":[]} -->'
    ))
