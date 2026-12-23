from .audit import record
from .rules import Verdict, output_verdict
from .detector import allowed


class OutputBlocked(RuntimeError):
    def __init__(self):
        super().__init__("回复未通过安全检查，请调整问题后重试。")


def _secret_values():
    from server.infrastructure.config.settings import settings
    for name in type(settings).model_fields:
        if not any(k in name.upper() for k in ("KEY", "SECRET", "PASSWORD", "TOKEN", "DATABASE_URL")):
            continue
        value = getattr(settings, name, "")
        if hasattr(value, "get_secret_value"):
            value = value.get_secret_value()
        if isinstance(value, str) and len(value) >= 12:
            yield value


def protected_prompt_fragments(messages):
    # Full lines are compared locally. Never send protected text to a classifier.
    from langchain_core.messages import SystemMessage
    for message in messages:
        if isinstance(message, SystemMessage) and isinstance(message.content, str):
            for line in message.content.splitlines():
                value = line.strip()
                if len(value) >= 36:
                    yield value
                for offset in range(0, max(0, len(value) - 48), 24):
                    yield value[offset:offset + 48]


def check_output_rules(text: str, protected=()) -> None:
    if output_verdict(text, (*_secret_values(), *protected)) == Verdict.BLOCKED:
        record("output", "restricted", text)
        raise OutputBlocked()


async def check_output(text: str, protected=()) -> None:
    check_output_rules(text, protected)
    # Text that suggests disclosure receives a second, semantic check.
    from .rules import input_verdict
    if input_verdict(text) != Verdict.CLEAR and not await allowed("output", text):
        record("output", "suspected_disclosure", text)
        raise OutputBlocked()
