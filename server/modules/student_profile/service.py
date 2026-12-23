"""Only update grade when a student explicitly names it."""

import re

from .schemas import StudentProfile


def grade_in(quote: str) -> int | None:
    for offset, pattern in [
        (9, r"高(?:中)?([一二三123])"),
        (6, r"初(?:中)?([一二三123])"),
        (0, r"(十二|十一|十|[一二三四五六七八九]|1[012]|[1-9])年级"),
    ]:
        match = re.search(pattern, quote)
        if match:
            v = match[1]
            return offset + (
                int(v)
                if v.isdigit()
                else "一 二 三 四 五 六 七 八 九 十 十一 十二".split().index(v) + 1
            )
    return None


def valid_fact(field, value, quote):
    StudentProfile.model_validate({field: value})
    if value is None or re.search(
        r"假如|假设|如果|比如|我(?:的)?(?:弟|妹|哥|姐|同学|孩子)|曾经|去年|明年|以后|升入.*之前",
        quote,
    ):
        return False
    if field == "grade":
        return grade_in(quote) == value
    return value in quote


def stage(grade):
    return "小学" if grade <= 6 else "初中" if grade <= 9 else "高中"
