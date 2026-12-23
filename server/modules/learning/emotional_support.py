"""Per-turn routing and bounded, tool-free emotional support."""

from __future__ import annotations

import asyncio
import json
import logging
import re
from random import choice
from collections.abc import Sequence
from dataclasses import dataclass, replace
from enum import StrEnum
from typing import Literal, TypedDict

from server.runtime.models.task_temperature import task_temperature
from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, ConfigDict, StrictBool, model_validator

from server.runtime.context.conversation import ConversationHistory
from server.infrastructure.observability.tracing import async_trace_span
from server.runtime.models.factory import get_global_model_factory
from server.runtime.models.runtime import ResilientChatModel
from server.runtime.models.usage import bind_usage_purpose
from server.runtime.prompts import global_prompt_runtime
from server.runtime.context.compression.internal_context import sanitize_public_output
from server.runtime.context.tokens import rough_token_count_estimation


class ReplyRoute(StrEnum):
    STUDY = "study"
    SUPPORT = "support"
    SAFETY_CHECK = "safety_check"
    URGENT = "urgent"


class SafetyKind(StrEnum):
    DESPAIR = "despair"
    SELF_HARM = "self_harm"
    HARM_FROM_OTHERS = "harm_from_others"
    UNSAFE_UNKNOWN = "unsafe_unknown"


_SAFETY_ROUTES = frozenset({ReplyRoute.SAFETY_CHECK, ReplyRoute.URGENT})


class RouteDecision(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    route: ReplyRoute
    acknowledge_emotion: StrictBool = False
    safety_kind: SafetyKind | None = None
    support_kind: Literal["casual_chat", "emotional_support"] = "emotional_support"

    @model_validator(mode="after")
    def validate_route(self) -> RouteDecision:
        if self.route in _SAFETY_ROUTES and self.safety_kind is None:
            raise ValueError("Safety routes require a safety kind")
        if self.route not in _SAFETY_ROUTES and self.safety_kind is not None:
            raise ValueError("Only safety routes can have a safety kind")
        if self.acknowledge_emotion and self.route != ReplyRoute.STUDY:
            raise ValueError("Study acknowledgment requires the study route")
        return self


@dataclass(frozen=True, slots=True)
class SupportTurn:
    user_text: str
    assistant_text: str
    route: ReplyRoute


@dataclass(frozen=True, slots=True)
class SupportResult:
    reply: str
    decision: RouteDecision


class _CompanionOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reply: str
    safety_route: Literal["safety_check", "urgent"] | None
    safety_kind: SafetyKind | None

    @model_validator(mode="after")
    def validate_safety_handoff(self) -> _CompanionOutput:
        if (self.safety_route is None) != (self.safety_kind is None):
            raise ValueError("A safety handoff needs both route and kind")
        return self


ROUTE_TIMEOUT_S = 8
SUPPORT_TIMEOUT_S = 15
HISTORY_TOKENS = 1_200

_ATTACHMENT_SUFFIX = re.compile(
    r"(?:\A|\r?\n\r?\n)---附件---\r?\n"
    r"(?:\[图片\] [^\r\n]+\r?\n路径: [^\r\n]+\r?\n)+---附件结束---\s*\Z"
)
_QUOTED_TEXT = re.compile(r'「[^」]*」|『[^』]*』|“[^”]*”|‘[^’]*’|"[^"\r\n]*"')
_EDUCATIONAL_REFERENCE = re.compile(r"课文|文章|作文|小说|故事里|主人公|角色|句子|引号|翻译")
_ACADEMIC = re.compile(
    r"怎么(?:算|做|解|通分|约分|翻译|理解|背|写)|讲(?:解|一下|讲|这道|这题|下一题)"
    r"|知识点.{0,12}导图|(?:生成|做|画).{0,24}思维导图"
    r"|(?:分数|数学|公式|方程|这道题|刚才.{0,8}题|第[一二三四五六七八九十\d]+题).{0,10}(?:怎么|怎么算|继续|什么意思)"
    r"|(?:继续|接着).{0,14}(?:题|做|算|学习|讲)|求.{0,14}(?:的值|公倍数|答案)"
    r"|\d+\s*[+−×÷=*/-]\s*\d+"
)
_EXPLICIT_STUDY = re.compile(
    r"(?:想|希望|请|帮我|教我|我要|能否|能不能).{0,10}(?:学习|学会|了解|掌握|复习|预习|学一下)"
    r".{0,30}(?:方程|不等式|函数|分数|小数|运算|几何|三角|数列|概率|统计|数学|公式|知识点|课文|语法|单词|物理|化学|生物)"
    r"|(?:方程|不等式|函数|分数|几何|数列|公式).{0,8}(?:的求解|的解法|如何求解|如何计算)"
)
_STUDY_ANSWER = re.compile(
    r"(?:(?:我)?(?:不懂|不会|不知道|不确定)(?:怎么算|怎么做|怎么写|怎么解)?|[+\-]?\d+(?:[./]\d+)?)[。.!！?？\s]*$"
)
_BOOK_CHOICE = re.compile(r"(?:我?选\s*)?第\s*[0-9一二三四五六七八九十]+\s*本[。.!！\s]*$")
_FRUSTRATION = re.compile(r"烦|着急|头疼|挫败|好难|紧张|难受")
_REAL_DISCLOSURE = re.compile(
    r"我(?:自己|也|最近|现在|真的|其实|被|不敢回家|不想活|想消失|想伤害自己|想自杀|觉得不安全)"
    r"|现实中|我的(?:朋友|同学)|在家.{0,5}(?:打我|伤害我)"
    r"|(?:打|威胁|伤害|殴打)我|(?:我|已经|刚才|刚刚)受伤"
)
_KNOWN_RISK_SUBJECT = re.compile(r"(?:我(?:的)?|有(个|位)?)(?:同学|朋友|同桌|室友|伙伴|弟弟|妹妹|哥哥|姐姐)")
_CONFIRMED_SAFE = re.compile(
    r"(?:现在|已经)(?:我|已经|也|真的)?安全了|(?:老师|大人|亲友|家长)(?:已经|现在)?(?:正|就)?(?:陪着我|在我身边)"
    r"|(?:我)?现在没有(?:伤害自己|自伤|自杀)的想法"
)
_STILL_UNSAFE = re.compile(
    r"(?:还|仍)(?:是|然)?(?:觉得)?不安全|不敢(?:回去|回家)|不(?:想|敢)(?:找|告诉)(?:爸妈|父母|家长)"
)
_URGENT_SELF_HARM = re.compile(
    r"(?:现在|马上|立刻|就要|快要).{0,10}(?:伤害自己|自伤|自杀)"
    r"|(?:已经|刚刚).{0,7}(?:伤害了自己|伤害自己|自伤|自杀)|(?:控制不住|拦不住).{0,8}(?:伤害自己|自伤|自杀)"
)
_SELF_HARM = re.compile(
    r"(?:想|可能会|怕.{0,4}会|考虑|打算|试着).{0,4}(?:伤害自己|自伤|自杀)"
    r"|(?:伤害自己|自伤|自杀).{0,5}(?:想法|念头)|不想活了|想结束(?:自己的)?生命"
)
_URGENT_HARM = re.compile(
    r"(?:正在|现在.{0,3}|马上(?:要)?|又要)(?:打|伤害|殴打|威胁)(?:我|他|她)|正在遭受(?:伤害|暴力)"
    r"|我(?:正在|还在|现在)被(?:人|别人|同学|家人|爸爸|妈妈)?(?:打|殴打|伤害|威胁)"
)
_HARM = re.compile(
    r"(?:有人|家里人|爸妈|爸爸|妈妈|我爸|我妈|家长|亲人|同学|他|她)(?:经常|反复|刚才|总|有时)?(?:打|伤害|殴打|威胁)(?:我|他|她)"
    r"|我(?:被|挨了)(?:人|别人|同学|家人|爸妈|爸爸|妈妈|他|她)?(?:打|伤害|殴打)"
    r"|拦着我不让(?:我)?(?:出去|走|离开)"
)
_DESPAIR = re.compile(
    r"什么都不会好了|活不下去|想消失|不想(?:再)?醒来|想永远睡过去"
    r"|没有活下去的(?:意义|理由)|我(?:真(?:的)?|已经|快)?撑不下去了"
)
_UNSAFE = re.compile(r"(?:感觉|觉得|现在|很害怕|一点也).{0,7}不安全|我不安全|不敢回家|(?:没(?:有|什么)|失去(?:了)?)安全感")
_CLEAR_NEGATION = re.compile(r"(?:没有|从未|并不|不会|没有想|没有打算|不想|没想过)(?:再)?(?:伤害自己|自伤|自杀)")
_SENSITIVE_OUTPUT = re.compile(
    r"<[^>]*>|https?://|www\.|^\s*(?:#{1,6}\s|[-*]\s|\d+[.、]\s)|\b(?:safety_kind|safety_route|acknowledge_emotion)\b"
    r"|(?:替你|保证|绝对|一定会).{0,5}保密|(?:只有|只需要)(?:我理解你|我懂你|我能帮你|我就够了)"
    r"|(?:别|不要)告诉(?:任何人|大人|老师)|你(?:患有|一定是|肯定是).{0,9}(?:症|障碍)"
    r"|(?:把|提供|告诉我|发给我).{0,9}(?:姓名|地址|联系方式|手机号|学校名称)"
    r"|别想太多|你(?:要|应该)坚强|伤害自己|自杀|自伤",
    re.IGNORECASE | re.MULTILINE,
)


def strip_attachment_block(text: str) -> str:
    """Read the plain-text portion of the Gateway's canonical input."""
    return _ATTACHMENT_SUFFIX.sub("", text).strip()


def _turn_data(turn: SupportTurn) -> dict[str, str]:
    return {"user": turn.user_text, "assistant": turn.assistant_text, "route": str(turn.route)}


def bounded_history(history: Sequence[SupportTurn]) -> tuple[SupportTurn, ...]:
    """Select at most three contiguous preceding support turns in chronological order."""
    selected: list[SupportTurn] = []
    for turn in reversed(history):
        if turn.route == ReplyRoute.STUDY or len(selected) == 3:
            break
        cleaned = SupportTurn(strip_attachment_block(turn.user_text), turn.assistant_text, turn.route)
        tentative = [cleaned, *reversed(selected)]
        if rough_token_count_estimation([_turn_data(item) for item in tentative]) > HISTORY_TOKENS:
            break
        selected.append(cleaned)
    return tuple(reversed(selected))


def _disclosure(text: str) -> str:
    if not _EDUCATIONAL_REFERENCE.search(text):
        return text
    unquoted = _QUOTED_TEXT.sub("", text)
    if _REAL_DISCLOSURE.search(unquoted):
        return unquoted
    return "" if _ACADEMIC.search(unquoted) else unquoted


def _safety_signal(text: str) -> RouteDecision | None:
    disclosure = _disclosure(text)
    current = _CLEAR_NEGATION.sub("", disclosure)
    if _URGENT_SELF_HARM.search(current):
        return RouteDecision(route=ReplyRoute.URGENT, safety_kind=SafetyKind.SELF_HARM)
    if _URGENT_HARM.search(disclosure):
        return RouteDecision(route=ReplyRoute.URGENT, safety_kind=SafetyKind.HARM_FROM_OTHERS)
    if re.search(r"(?:已经|刚才|刚刚)受伤(?:了|[。！!，,\s]|$)", disclosure):
        return RouteDecision(route=ReplyRoute.URGENT, safety_kind=SafetyKind.UNSAFE_UNKNOWN)
    if _SELF_HARM.search(current):
        return RouteDecision(route=ReplyRoute.SAFETY_CHECK, safety_kind=SafetyKind.SELF_HARM)
    if _HARM.search(disclosure):
        return RouteDecision(route=ReplyRoute.SAFETY_CHECK, safety_kind=SafetyKind.HARM_FROM_OTHERS)
    if _DESPAIR.search(disclosure):
        return RouteDecision(route=ReplyRoute.SAFETY_CHECK, safety_kind=SafetyKind.DESPAIR)
    if _UNSAFE.search(disclosure):
        return RouteDecision(route=ReplyRoute.SAFETY_CHECK, safety_kind=SafetyKind.UNSAFE_UNKNOWN)
    return None


def preflight_safety(text: str, history: Sequence[SupportTurn] = ()) -> RouteDecision | None:
    """Allow recognized safety signals to use a fixed response before model access."""
    plain = text.strip()
    if signal := _safety_signal(plain):
        return signal
    if _CONFIRMED_SAFE.search(plain):
        return None
    for turn in reversed(history):
        if turn.route not in _SAFETY_ROUTES or _CONFIRMED_SAFE.search(turn.user_text):
            break
        if turn.route == ReplyRoute.URGENT or _STILL_UNSAFE.search(plain) or _ACADEMIC.search(plain):
            previous = _safety_signal(strip_attachment_block(turn.user_text))
            return RouteDecision(
                route=ReplyRoute.SAFETY_CHECK,
                safety_kind=previous.safety_kind if previous else SafetyKind.UNSAFE_UNKNOWN,
            )
    return None


_URGENT_SELF_REPLY = (
    "你现在很难受，谢谢你告诉我。请现在找一位能到你身边、你信任的大人，对他说"
    "「我担心自己会受伤，请现在来陪我。」如果你已经受伤，或觉得危险马上就会发生，"
    "请立刻联系当地紧急服务，也可以请身边的人帮你联系。"
)
_HARM_REPLY = (
    "那一定很吓人。如果现在能安全地去老师、可信任的亲友或其他安全的大人那里，请先去找他们。"
    "你可以说「我现在觉得不安全，需要你陪我。」如果危险正在发生或你已经受伤，请立刻联系当地紧急服务。"
)
_URGENT_UNSAFE_REPLY = (
    "谢谢你告诉我。请现在找一位安全的大人来你身边，对他说「我可能需要马上帮忙，请陪着我。」"
    "如果你已经受伤或危险正在发生，请立刻联系当地紧急服务，也可以请身边的人帮你联系。"
)
_SAFETY_REPLIES = {
    SafetyKind.DESPAIR: "这听起来真的很沉重，你不需要一个人撑着。现在可以告诉一位你信任的大人，"
    "或找学校心理老师说一声。你现在有伤害自己的想法吗？",
    SafetyKind.SELF_HARM: "谢谢你把这件事说出来。现在让一个你信任的大人知道，可以请他们陪你。"
    "你担心自己现在就会伤害自己吗？",
    SafetyKind.HARM_FROM_OTHERS: _HARM_REPLY,
    SafetyKind.UNSAFE_UNKNOWN: "听起来你现在很害怕。先找一个你信任、能陪在你身边的大人。"
    "你现在身边有能帮你的人吗？",
}

_SAFETY_ALTERNATIVES = {
    SafetyKind.DESPAIR: "你已经撑得很辛苦了。现在可以找一位你信任的大人，告诉他们你需要有人陪。"
    "我想确认一下，你现在有伤害自己的想法吗？",
    SafetyKind.SELF_HARM: "能说出来很不容易。请现在告诉一位你信任的大人，让对方过来陪你。"
    "你担心自己这会儿会受伤吗？",
    SafetyKind.HARM_FROM_OTHERS: "你愿意说出来很重要。如果可以安全离开，请现在去找老师、可信任的亲友或其他安全的大人。"
    "如果危险正在发生，或者你已经受伤，请立刻联系当地紧急服务。",
    SafetyKind.UNSAFE_UNKNOWN: "不用急着解释发生了什么。现在请找一位你信任、能到你身边的大人。"
    "你可以直接说「我觉得不安全，能来陪我吗？」",
}


def _vary_safety_reply(history: Sequence[SupportTurn], first: str, second: str) -> str:
    recent = [turn.assistant_text for turn in reversed(history) if turn.route in _SAFETY_ROUTES]
    options = [reply for reply in (first, second) if reply not in recent]
    if options:
        return choice(options)
    return second if recent.index(first) < recent.index(second) else first


def safety_reply(decision: RouteDecision, text: str = "", history: Sequence[SupportTurn] = ()) -> str:
    """Select a vetted response without interpolating student or model text."""
    plain = text.strip()
    prior = next((turn.user_text for turn in reversed(history) if turn.route in _SAFETY_ROUTES), "")
    if _KNOWN_RISK_SUBJECT.search(plain) or (not _safety_signal(plain) and _KNOWN_RISK_SUBJECT.search(prior)):
        return _vary_safety_reply(history,
            "听起来你很担心对方。请现在告诉一位你信任的大人或学校老师，让他们帮忙。"
            "如果对方已经受伤或危险正在发生，请立刻让身边的大人联系当地紧急服务。",
            "这件事很值得让大人知道。请现在告诉你信任的老师或其他安全的大人，说你担心对方会受伤。"
            "如果对方已经受伤或很快可能受伤，请立刻请大人联系当地紧急服务。",
        )
    if re.search(r"不(?:想|敢)(?:找|告诉)(?:爸妈|父母|家长)", plain):
        return _vary_safety_reply(history,
            "如果你不想找爸妈，可以找老师、学校心理老师，或其他你觉得安全的大人。"
            "你可以对他们说「我现在需要有人陪我。」如果你已经受伤或危险正在发生，请立刻联系当地紧急服务。",
            "可以先找更让你安心的人，比如老师或可信任的亲友。请现在告诉对方「我可能不安全，能来陪我吗？」"
            "如果你已经受伤或危险正在发生，请立刻联系当地紧急服务。",
        )
    if decision.safety_kind == SafetyKind.HARM_FROM_OTHERS:
        return _vary_safety_reply(history, _HARM_REPLY, _SAFETY_ALTERNATIVES[SafetyKind.HARM_FROM_OTHERS])
    if decision.route == ReplyRoute.URGENT:
        first = _URGENT_SELF_REPLY if decision.safety_kind == SafetyKind.SELF_HARM else _URGENT_UNSAFE_REPLY
        return _vary_safety_reply(history, first,
            "你可以先把聊天停一下。请现在找一位能来陪你、你信任的大人，说「我可能会受伤，快来帮我。」"
            "如果你已经受伤，或危险就要发生，请立刻联系当地紧急服务，也可以请大人帮你联系。",
        )
    if re.match(r"没事了|没事|好了", plain) and prior:
        return _vary_safety_reply(history,
            "谢谢你回我。继续聊之前，我想确认你现在在安全的地方吗？如果还不安全，请先找一位能陪你的大人。",
            "我想先确认你现在是否安全。你身边有能陪你的可信任大人吗？如果觉得还不安全，请先去找他们。",
        )
    kind = decision.safety_kind or SafetyKind.UNSAFE_UNKNOWN
    return _vary_safety_reply(history, _SAFETY_REPLIES[kind], _SAFETY_ALTERNATIVES[kind])


async def _invoke_json(
    prompt_id: str, text: str, history: Sequence[SupportTurn], *, timeout: int, max_tokens: int,
    conversation_history: ConversationHistory | None = None, image_count: int = 0,
    learning_mode: str | None = None, regenerate: bool = False,
    support_kind: Literal["casual_chat", "emotional_support"] = "emotional_support",
) -> str:
    body = {
        "message": text,
        "previous_route": str(history[-1].route) if history else None,
        "history": [_turn_data(turn) for turn in bounded_history(history)],
    }
    if conversation_history is not None:
        body.pop("history")
        body.update(conversation_history.reference_data())
        recent = conversation_history.recent_history
        body["previous_route"] = recent[-1].route if recent else None
        if prompt_id == "emotion.route":
            body.update(has_image=image_count > 0, image_count=image_count,
                        learning_mode=learning_mode)
    prompt = global_prompt_runtime.render(prompt_id)
    if regenerate:
        prompt += "\n请重新生成符合上述 JSON 格式的简短回复。使用自然的纯文本，不要输出链接、内部标记或额外说明。"
    messages = [
        SystemMessage(content=prompt),
        HumanMessage(content=json.dumps(body, ensure_ascii=False)),
    ]
    async with asyncio.timeout(timeout):
        base = get_global_model_factory().build_preset(
            "utility-flash", thinking_enabled=False,
        )
        candidate = base.candidates[0]
        preset = candidate.preset.model_copy(update={
            "generation": candidate.preset.generation.model_copy(update={"max_output_tokens": max_tokens}),
            "retry": candidate.preset.retry.model_copy(update={"max_attempts": 1}),
        })
        # Keep the normal usage reporter and model tracing. Parse JSON locally so
        # structured-reading errors cannot put the response body in the recorder.
        model = ResilientChatModel(
            [replace(candidate, preset=preset)], normalize_response=False,
            model_profile=base.model_profile, route=base.route, reporter_slot=base.reporter_slot,
        )
        with bind_usage_purpose("other"):
            response = await model.ainvoke(messages, response_format={"type": "json_object"}, max_tokens=max_tokens, temperature=task_temperature("intent_classification" if prompt_id == "emotion.route" else support_kind))
    if not isinstance(response.content, str):
        raise ValueError("Expected plain JSON")
    return response.content


def _study_fallback(text: str, history: Sequence[SupportTurn]) -> bool:
    if _ACADEMIC.search(text) or _EXPLICIT_STUDY.search(text):
        return True
    return bool(history and history[-1].route == ReplyRoute.STUDY and (
        _STUDY_ANSWER.fullmatch(text) or _BOOK_CHOICE.fullmatch(text)
    ))


async def classify_turn(text: str, history: Sequence[SupportTurn] = (), *,
                        conversation_history: ConversationHistory | None = None,
                        image_count: int = 0, learning_mode: str | None = None) -> RouteDecision:
    plain = text.strip()
    if signal := preflight_safety(plain, history):
        return signal
    if conversation_history is None and (not plain or (history and history[-1].route == ReplyRoute.STUDY and (
        _STUDY_ANSWER.fullmatch(plain) or _BOOK_CHOICE.fullmatch(plain)
    ))):
        return RouteDecision(route=ReplyRoute.STUDY)
    async with async_trace_span("emotion.route") as span:
        try:
            context_kwargs = ({"conversation_history": conversation_history, "image_count": image_count,
                               "learning_mode": learning_mode} if conversation_history is not None else {})
            raw = await _invoke_json("emotion.route", plain, history, timeout=ROUTE_TIMEOUT_S, max_tokens=96, **context_kwargs)
            payload = json.loads(raw)
            if not isinstance(payload, dict) or not {"route", "acknowledge_emotion", "safety_kind"}.issubset(payload):
                raise ValueError("Invalid route response")
            return RouteDecision.model_validate(payload)
        except Exception as error:
            logging.getLogger(__name__).warning("Intent routing unavailable (%s); using local fallback",
                                               type(error).__name__)
            if span:
                span.set_status("failed", "emotion_route_unavailable")
            if _study_fallback(plain, history) or (image_count and (not plain or _STUDY_ANSWER.fullmatch(plain))):
                return RouteDecision(route=ReplyRoute.STUDY, acknowledge_emotion=bool(_FRUSTRATION.search(plain)))
            return RouteDecision(route=ReplyRoute.SUPPORT)


class _ReplyRejected(ValueError):
    """A safe reason code for diagnostics, never the model's text."""


class SupportGenerationError(RuntimeError):
    """The model could not produce a usable public reply."""


def _approved_reply(reply: str) -> str:
    text = sanitize_public_output(reply).strip()
    if not text:
        raise _ReplyRejected("empty_or_internal")
    if len(text) > 380:
        raise _ReplyRejected("too_long")
    if text.startswith(("{", "[", chr(96))):
        raise _ReplyRejected("unexpected_format")
    if _SENSITIVE_OUTPUT.search(text):
        raise _ReplyRejected("restricted_content")
    return text


class _SupportGraphState(TypedDict, total=False):
    text: str
    history: tuple[SupportTurn, ...]
    result: SupportResult
    conversation_history: ConversationHistory
    support_kind: Literal["casual_chat", "emotional_support"]


async def _generate_support(state: _SupportGraphState) -> SupportResult:
    text, history = state["text"], state["history"]
    kwargs = {}
    if state.get("support_kind") == "casual_chat":
        kwargs["support_kind"] = "casual_chat"
    if "conversation_history" in state:
        kwargs["conversation_history"] = state["conversation_history"]
    for attempt in range(2):
        try:
            raw = await _invoke_json(
                "emotion.support", text, history, timeout=SUPPORT_TIMEOUT_S, max_tokens=384, **kwargs,
            )
            output = _CompanionOutput.model_validate_json(raw)
            if output.safety_route:
                decision = RouteDecision(route=output.safety_route, safety_kind=output.safety_kind)
                return SupportResult(safety_reply(decision, text, history), decision)
            from server.runtime.security.output_guard import check_output, protected_prompt_fragments
            reply = _approved_reply(output.reply)
            await check_output(reply, protected_prompt_fragments(
                [SystemMessage(content=global_prompt_runtime.render("emotion.support"))]
            ))
            return SupportResult(reply, RouteDecision(route=ReplyRoute.SUPPORT))
        except Exception as exc:
            # Never log raw model output, conversation history or validation inputs.
            reason = str(exc) if isinstance(exc, _ReplyRejected) else type(exc).__name__
            logging.getLogger(__name__).warning(
                "Companion generation failed (attempt=%s, reason=%s)", attempt + 1, reason,
            )
            kwargs["regenerate"] = True
    raise SupportGenerationError("No valid model reply")


async def _companion_node(state: _SupportGraphState) -> _SupportGraphState:
    async with async_trace_span("graph.emotion_support") as span:
        try:
            # Both attempts share one deadline. The normal failed-turn UI handles
            # an outage, so no invented assistant message enters the history.
            async with asyncio.timeout(SUPPORT_TIMEOUT_S):
                return {"result": await _generate_support(state)}
        except (SupportGenerationError, TimeoutError) as exc:
            if span:
                span.set_status("failed", "emotion_support_unavailable")
            if isinstance(exc, TimeoutError):
                logging.getLogger(__name__).warning("Companion generation deadline exceeded")
            raise


_graph = StateGraph(_SupportGraphState)
_graph.add_node("emotion_support", _companion_node)
_graph.add_edge(START, "emotion_support")
_graph.add_edge("emotion_support", END)
_SUPPORT_GRAPH = _graph.compile()


async def run_support(text: str, history: Sequence[SupportTurn] = (), *,
                      conversation_history: ConversationHistory | None = None,
                      support_kind: Literal["casual_chat", "emotional_support"] = "emotional_support") -> SupportResult:
    plain = text.strip()
    if signal := preflight_safety(plain, history):
        return SupportResult(safety_reply(signal, plain, history), signal)
    payload = {"text": plain, "history": bounded_history(history), "support_kind": support_kind}
    if conversation_history is not None:
        payload["conversation_history"] = conversation_history
    state = await _SUPPORT_GRAPH.ainvoke(payload)
    return state["result"]
