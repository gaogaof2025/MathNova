
from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from typing import Any


_FIXED_TZ_OFFSETS: dict[str, timedelta] = {
    "UTC": timedelta(0),
    "Asia/Shanghai": timedelta(hours=8),
    "Asia/Hong_Kong": timedelta(hours=8),
    "Asia/Taipei": timedelta(hours=8),
    "Asia/Macau": timedelta(hours=8),
    "Asia/Singapore": timedelta(hours=8),
    "Asia/Tokyo": timedelta(hours=9),
    "Asia/Seoul": timedelta(hours=9),
}

_OFFSET_RE = re.compile(r"^([+-])(\d{1,2})(?::?(\d{2}))?$")


# 解析固定时区偏移量。
def utc_offset_for(timezone_name: str) -> timedelta:
    name = (timezone_name or "UTC").strip()
    if name in _FIXED_TZ_OFFSETS:
        return _FIXED_TZ_OFFSETS[name]
    match = _OFFSET_RE.match(name)
    if match:
        sign = 1 if match.group(1) == "+" else -1
        hours = int(match.group(2))
        minutes = int(match.group(3) or 0)
        if hours > 14 or minutes > 59:
            raise ValueError(f"无效的统计时区偏移：{timezone_name}")
        return timedelta(hours=sign * hours, minutes=sign * minutes)
    raise ValueError(f"不支持的统计时区：{timezone_name}")


# 转换轮次时间并计算本地统计日期和小时。
def localize_turn_time(value: Any, timezone_name: str = "UTC") -> tuple[str, int | None, int | None]:
    if not hasattr(value, "strftime"):
        return str(value)[:10], None, None
    offset = utc_offset_for(timezone_name)
    aware = value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value
    local = aware.astimezone(timezone(offset))
    return local.strftime("%Y-%m-%d"), local.hour, local.weekday()


# 获取统计时区当前日期。
def analytics_today(timezone_name: str = "UTC", *, now: datetime | None = None) -> date:
    current = now or datetime.now(timezone.utc)
    day, _, _ = localize_turn_time(current, timezone_name)
    return date.fromisoformat(day)
