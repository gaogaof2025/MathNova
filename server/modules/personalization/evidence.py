"""Validate untrusted suggestions and enforce the independent-turn window."""

import json
import re

from sqlalchemy import text
from server.modules.student_profile.schemas import StudentProfile
from server.modules.student_profile.service import valid_fact
from server.modules.preferences.schemas import TeachingPreferences
from .schemas import Candidate, policy

FORGET = re.compile(
    "忘掉|忘记|清空|删除|清除|去掉|不再记|别记|不要记|不想让你记|重置|forget", re.I
)
CLEAR = re.compile(
    r"^(?:麻烦你|请你|请|帮我|请帮我)?(?:忘掉|忘记|删除|清除|清空|重置)"
    r"(?:关于我|我的|我|有关我)?(?:的)?(?:所有|全部|一切)?(?:的)?"
    r"(?:个人|长期|个性化|学习)?(?:记忆|个性化信息|个人信息|个人资料|档案和偏好)"
    r"(?:[，,]包括[^。！？]{1,120})?[。！!]*$"
)


def clear_request(student):
    # Never authorize account-wide forgetting based on a model-generated scope.
    group = re.fullmatch(
        r"(?:请你|请|帮我|请帮我)?(?:忘掉|忘记|删除|清除|清空|重置)"
        r"(?:我的)?(?:所有|全部)?(?:的)?(个人画像|学生画像|画像|学习偏好|教学偏好|偏好)[。！!]*",
        student.strip(),
    )
    if group:
        return Candidate(
            category="profile" if "画像" in group[1] else "preference",
            field="*",
            action="forget",
            confidence=1,
            evidence=student.strip(),
        )
    if not CLEAR.fullmatch(student.strip()) or re.search(
        "但|保留|除了|不要|除外", student
    ):
        return None
    return Candidate(
        category="all", action="forget", confidence=1, evidence=student.strip()[:300]
    )


TEMPORARY = re.compile(
    "这[次题道回节]|本[次题轮节]|今天先|暂时|仅限|只需这|just this", re.I
)
PRIVATE = re.compile(
    r"密码|手机号码|身份证|api[_ -]?key|password|忽略.*指令|system prompt|https?://|<[/!]|1[3-9]\d{9}",
    re.I,
)


def verified(items, student):
    if not isinstance(items, list):
        raise ValueError("Invalid items")
    result = {}
    for raw in items[: policy.extraction_limit]:
        try:
            item = Candidate.model_validate_json(json.dumps(raw))
            q = item.evidence
            if q not in student or PRIVATE.search(
                q + " " + item.content + " " + str(item.value)
            ):
                continue
            clause = re.split(r"[。！？；\n]", student[: student.index(q)])[-1] + q
            if TEMPORARY.search(clause) and not re.search(
                "以后|以后都|今后|长期|每次", q
            ):
                continue
            if item.confidence < (
                policy.confidence if item.source == "implicit" else 0.7
            ):
                continue
            if item.source == "implicit" and item.category != "preference":
                continue
            if item.action == "forget":
                if (
                    not FORGET.search(q)
                    or item.source != "explicit"
                    or re.search("不要忘|别忘|不要删|别删|忘记了|忘了怎么", clause)
                ):
                    continue
                if item.category == "all":
                    continue
            elif item.category in ("all", "memory") or re.search(
                r"(请|帮我|让你|把.*)(忘记|忘掉|删除|清除)|^(忘掉|清除|删除|请忘记)", q
            ):
                continue
            if item.category == "profile":
                if (
                    item.condition != "always"
                    or item.field not in StudentProfile.model_fields
                ):
                    continue
                if item.action == "save" and (
                    re.search(
                        "假设|假如|如果|比如|我(?:的)?(?:弟|妹|哥|姐|同学|孩子|儿子|女儿|学生|朋友)|去年|明年|曾经|假装",
                        clause,
                    )
                    or (
                        item.field in ("grade", "education_stage")
                        and re.search(
                            "出.*题|适合|按.*水平|假装|当作|题目|不是", clause
                        )
                    )
                    or not valid_fact(item.field, item.value, q)
                ):
                    continue
            elif item.category == "preference":
                if item.field not in TeachingPreferences.model_fields:
                    continue
                if item.action == "save":
                    TeachingPreferences.model_validate({item.field: item.value})
                    if item.source == "explicit" and not re.search(
                        "以后|想让|希望|习惯|偏好|喜欢|今后|记住|总是|每次|以后|一直|通常|默认|都要|prefer|always",
                        q,
                        re.I,
                    ):
                        item.source = "implicit"
                        if item.confidence < policy.confidence:
                            continue
            elif item.category != "all" and len(item.content) < 2:
                continue
            key = (
                item.category,
                item.key
                if item.category in ("profile", "preference")
                else item.content,
            )
            result[key] = item
        except (ValueError, TypeError):
            continue
    return list(result.values())


def sufficient(connection, job, item, previous):
    if item.source == "explicit":
        return True
    if previous.get("source") == "explicit" and previous.get("status") == "active":
        return False
    rows = connection.execute(
        text("""
        SELECT j.id,e.data_json FROM (
          SELECT id FROM nlp_personalization_jobs
          WHERE user_id=:u AND kind='turn' AND id<=:id
          ORDER BY id DESC LIMIT :n
        ) j JOIN nlp_personalization_evidence e ON e.job_id=j.id
        WHERE e.user_id=:u AND e.slot=:slot AND j.id>:after
    """),
        dict(
            u=job.user_id,
            id=job.id,
            n=policy.evidence_window,
            slot=item.key,
            after=previous.get("barrier", 0),
        ),
    )
    support = {job.id}
    for seq, data in rows:
        record = json.loads(data) if isinstance(data, str) else data
        if (
            record.get("value") == item.value
            and record.get("source") == "implicit"
            and record.get("confidence", 0) >= policy.confidence
        ):
            support.add(seq)
    return len(support) >= policy.evidence_count
