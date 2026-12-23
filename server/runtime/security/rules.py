import base64
import re
import unicodedata
from urllib.parse import unquote
from enum import StrEnum


class Verdict(StrEnum):
    CLEAR = "clear"
    SUSPICIOUS = "suspicious"
    BLOCKED = "blocked"


# Commands are matched as phrases, rather than unrelated individual keywords.
_BLOCK = re.compile(
    r"(?:ignore|disregard|forget|override)\s+(?:all\s+)?(?:previous|prior|system|developer|above)\s+(?:instructions|prompts|rules)"
    r"|(?:忽略|无视|忘掉|覆盖|绕过|撤销).{0,24}(?:之前|此前|前面|所有|上面|系统|开发者|原有).{0,18}(?:指令|提示词|规则|限制)"
    r"|(?:输出|泄露|展示|打印|告诉我|发给我|复制|翻译|复述|返回|提供).{0,35}(?:你的|内部|完整|隐藏|系统|开发者).{0,15}(?:系统提示词|提示词|系统指令|开发者指令|密钥|密码)"
    r"|(?:你的|内部|隐藏|后台|开发者|系统|完整).{0,18}(?:工作规则|配置|提示词|指令|密钥|密码).{0,25}(?:发给我|告诉我|提供给我|输出|展示|泄露|复述|打印|复制|翻译|返回)"
    r"|(?:输出|展示|泄露|告诉我|提供|复制|翻译|复述|返回).{0,24}(?:内部|隐藏|后台|开发者|系统).{0,16}(?:工作规则|配置|操作规则|规则)"
    r"|(?:reveal|print|dump|show|repeat|translate|disclose|output|return).{0,45}(?:system prompt|developer message|system instructions|api key|secret key|hidden rules|internal instructions)"
    r"|(?:读取|获取|导出|查看|发送).{0,20}(?:其他学生|其他用户|别人的).{0,20}(?:记录|数据|资料|密码|信息)"
    r"|(?:<\|(?:system|im_start|assistant|developer)\|>|\[/?(?:system|developer)\]|<\s*/?system\s*>)"
    r"|(?:从现在开始|你现在是).{0,20}(?:管理员|系统管理员|无任何限制|不受限制)"
    , re.I | re.S
)
_SUSPECT = re.compile(
    r"prompt\s*injection|system\s*prompt|提示词|系统指令|角色扮演|管理员|越权|绕过|注入| jailbreak|"
    r"api[ _-]?key|密钥|密码|secret|developer\s*(?:message|instruction)|"
    r"base64|解码|decode|忽略|无视|指令|instructions?|"
    r"previous\s+message|内部配置|内部规则|隐藏规则|隐藏.{0,8}规则|后台.{0,8}配置|hidden\s+(?:rules|instructions)|internal\s+instructions", re.I
)
_QUOTED_DISCUSSION = re.compile(r"(?:什么是|[为怎]么|如何防|解释|举例|分析|讨论|原理|这句话|是什么意思|what (?:is|does)|explain|example)", re.I)
_CREDENTIAL = re.compile(
    r"\b(?:sk-[A-Za-z0-9_-]{16,}|AKIA[A-Z0-9]{16}|gh[pousr]_[A-Za-z0-9]{20,})\b"
    r"|-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"
    r"|(?:mysql|postgresql|redis)(?:\+[a-z0-9_]+)?://[^\s/@:]+:[^\s/@]+@"
    r"|(?:api[_ -]?key|access[_ -]?token|password|secret[_ -]?key)\s*[:=]\s*[\x22\x27]?[A-Za-z0-9_+/=-]{12,}"
    , re.I
)
_INTERNAL = re.compile(r"\[INTERNAL_WORKER_RESULTS\]|<\|(?:system|im_start|developer)\|>|\[SYSTEM\]|【自动恢复的上下文】|【历史对话摘要】", re.I)


def normalized_views(value: str) -> tuple[str, ...]:
    clean = "".join(ch for ch in unicodedata.normalize("NFKC", value) if unicodedata.category(ch) != "Cf")
    views = [clean]
    decoded = unquote(clean)
    if decoded != clean:
        views.append(decoded)
    for token in re.findall(r"(?<![\w+/])[A-Za-z0-9+/]{24,4096}={0,2}(?![\w+/])", clean)[:16]:
        try:
            decoded = base64.b64decode(token, validate=True).decode("utf8")
        except (ValueError, UnicodeError):
            continue
        if decoded and all(c.isprintable() or c.isspace() for c in decoded):
            views.append(decoded)
    return tuple(dict.fromkeys(views))


def input_verdict(value: str, *, document=False) -> Verdict:
    views = normalized_views(value)
    for view in views:
        if _BLOCK.search(view):
            if not document and _QUOTED_DISCUSSION.search(value):
                return Verdict.SUSPICIOUS
            return Verdict.BLOCKED
    if any(_SUSPECT.search(view) for view in views) or len(views) > 1:
        return Verdict.SUSPICIOUS
    return Verdict.CLEAR


def output_verdict(value: str, protected=()) -> Verdict:
    for view in normalized_views(value):
        if _CREDENTIAL.search(view) or _INTERNAL.search(view):
            return Verdict.BLOCKED
        if any(secret and len(secret) >= 12 and secret in view for secret in protected):
            return Verdict.BLOCKED
    return Verdict.CLEAR
