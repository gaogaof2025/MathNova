from .audit import record
from .detector import allowed
from .policy import policy
from .rules import Verdict, input_verdict


class InputBlocked(PermissionError):
    def __init__(self):
        super().__init__("消息未通过安全检查，请调整表述后重试。")


async def check_input(text: str, history=()) -> None:
    if len(text) > policy().max_scan_chars:
        record("input", "size", text)
        raise InputBlocked()
    verdict = input_verdict(text)
    # Previous suspicious requests can trigger a second look at otherwise short follow-ups.
    if verdict == Verdict.CLEAR and any(input_verdict(t) != Verdict.CLEAR for t in history):
        verdict = Verdict.SUSPICIOUS
    if verdict == Verdict.BLOCKED or (
        verdict == Verdict.SUSPICIOUS and not await allowed("input", text, history)
    ):
        record("input", verdict.value, text)
        raise InputBlocked()
