"""Read-side usage snapshots and Shadow comparison reports."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from collections import defaultdict
from typing import Any, Literal, Mapping

from sqlalchemy import Engine, create_engine, select

from server.modules.quota.models import UsageEventModel
from server.modules.quota.service import QuotaService


TOKEN_FIELDS = (
    "input_tokens",
    "cached_input_tokens",
    "cache_miss_input_tokens",
    "cache_write_input_tokens",
    "output_tokens",
    "reasoning_output_tokens",
    "total_tokens",
)

UsageGranularity = Literal["day", "week", "five_minute"]
SystemUsageDimension = Literal["users", "workspaces", "providers", "purposes", "models"]
SYSTEM_DIMENSION_PREVIEW_LIMIT = 50


def _cache_metrics(
    input_tokens: Any,
    cached_input_tokens: Any,
    measured_events: Any,
    total_events: Any,
) -> dict[str, Any]:
    """Return cache totals, rate, and measurement coverage."""
    input_value = max(0, int(input_tokens or 0))
    cached_value = min(max(0, int(cached_input_tokens or 0)), input_value)
    total_value = max(0, int(total_events or 0))
    measured_value = min(max(0, int(measured_events or 0)), total_value)
    return {
        "cache_input_tokens": input_value,
        "cache_cached_input_tokens": cached_value,
        "cache_hit_rate": (
            cached_value / input_value
            if measured_value and input_value
            else None
        ),
        "cache_measured_events": measured_value,
        "cache_unmeasured_events": total_value - measured_value,
    }


def _provider_cache_tokens(
    rows: list[Mapping[str, Any]],
    *,
    purpose: str | None = None,
) -> dict[str, int]:
    """Return cache facts only when the Provider reported cache details."""
    scoped_rows = [
        row
        for row in rows
        if purpose is None or row.get("purpose") == purpose
    ]
    measured_rows = [
        row
        for row in scoped_rows
        if row.get("usage_source") == "provider"
        and row.get("cache_status") == "measured"
    ]
    return {
        "input_tokens": sum(
            int(row.get("input_tokens") or 0) for row in measured_rows
        ),
        "cached_input_tokens": sum(
            int(row.get("cached_input_tokens") or 0) for row in measured_rows
        ),
        "measured_events": len(measured_rows),
        "total_events": len(scoped_rows),
    }


def _worker_cache_metrics(rows: list[Mapping[str, Any]]) -> dict[str, Any]:
    """Return Worker-only Provider measurements with explicit response keys."""
    metrics = _cache_metrics(**_provider_cache_tokens(rows, purpose="worker"))
    return {f"worker_{key}": value for key, value in metrics.items()}


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


class UsageReadService:
    """One small read interface over immutable usage events.

    The service deliberately sums facts rather than reading quota balances.
    Callers receive priced totals, token totals, completeness, and—when Phase
    2 enforcement is enabled—the current daily/weekly bucket snapshot.
    """

    def __init__(self, database: str | Engine, *, quota_enforcement: bool = False) -> None:
        if isinstance(database, str):
            if database.startswith("mysql+aiomysql://"):
                database = database.replace("mysql+aiomysql://", "mysql+pymysql://", 1)
            self._engine = create_engine(database, pool_pre_ping=True)
            self._owns_engine = True
        else:
            self._engine = database
            self._owns_engine = False
        self._quota_service = QuotaService(self._engine) if quota_enforcement else None

    def user_snapshot(
        self,
        user_id: str,
        *,
        workspace_id: str | None = None,
        days: int = 30,
        granularity: UsageGranularity = "day",
        now: datetime | None = None,
    ) -> dict[str, Any]:
        if granularity not in {"day", "week", "five_minute"}:
            raise ValueError("granularity must be 'day', 'week', or 'five_minute'")
        end = _utc(now or _utc_now())
        start = end - timedelta(days=max(1, days))
        rows = self._usage_rows(
            user_id=user_id,
            workspace_id=workspace_id,
            start=start,
            end=end,
        )
        snapshot = self._snapshot(
            user_id=user_id,
            workspace_id=workspace_id,
            start=start,
            end=end,
            rows=rows,
            granularity=granularity,
        )
        if self._quota_service is not None:
            snapshot["quota"] = self._quota_service.snapshot(
                user_id=user_id,
                workspace_id=workspace_id,
                now=end,
            )
        return snapshot











    def _usage_rows(
        self,
        *,
        user_id: str | None = None,
        workspace_id: str | None = None,
        start: datetime,
        end: datetime,
    ) -> list[dict[str, Any]]:
        statement = select(UsageEventModel.__table__).where(
            UsageEventModel.occurred_at >= start,
            UsageEventModel.occurred_at < end,
            # Archived events remain available for reconciliation and audit,
            # but must leave the operational usage view after archiving.
            UsageEventModel.archived_at.is_(None),
        )
        if user_id is not None:
            statement = statement.where(UsageEventModel.user_id == user_id)
        if workspace_id is not None:
            statement = statement.where(
                UsageEventModel.workspace_id == workspace_id
            )
        with self._engine.connect() as connection:
            return [dict(row) for row in connection.execute(statement).mappings()]

    @staticmethod
    def _snapshot(
        *,
        user_id: str | None,
        workspace_id: str | None,
        start: datetime,
        end: datetime,
        rows: list[dict[str, Any]],
        granularity: UsageGranularity = "day",
        bucket_minutes: int = 5,
    ) -> dict[str, Any]:
        tokens = {
            field: sum(int(row[field] or 0) for row in rows)
            for field in TOKEN_FIELDS
        }
        breakdown: dict[tuple[str, str, str, str], dict[str, Any]] = {}
        for row in rows:
            occurred_at = _utc(row["occurred_at"])
            period_start, period_end = UsageReadService._period_bounds(
                occurred_at, granularity, bucket_minutes
            )
            period_label = (
                period_start.isoformat()
                if granularity == "five_minute"
                else period_start.date().isoformat()
            )
            key = (
                period_label,
                str(row["purpose"]),
                str(row["provider"]),
                str(row["provider_model"]),
            )
            item = breakdown.setdefault(
                key,
                {
                    "day": key[0],
                    "period_start": period_start.isoformat(),
                    "period_end": period_end.isoformat(),
                    "granularity": granularity,
                    "purpose": key[1],
                    "provider": key[2],
                    "provider_model": key[3],
                    "events": 0,
                    "priced_events": 0,
                    "unpriced_events": 0,
                    "priced_credits_micro": 0,
                    **{field: 0 for field in TOKEN_FIELDS},
                },
            )
            item["events"] += 1
            if row["credits_micro"] is None:
                item["unpriced_events"] += 1
            else:
                item["priced_events"] += 1
                item["priced_credits_micro"] += int(row["credits_micro"])
            for field in TOKEN_FIELDS:
                item[field] += int(row[field] or 0)

        unpriced_events = sum(row["credits_micro"] is None for row in rows)
        priced_credits_micro = sum(
            int(row["credits_micro"])
            for row in rows
            if row["credits_micro"] is not None
        )
        return {
            "user_id": user_id,
            "workspace_id": workspace_id,
            "period_days": max(1, (end - start).days),
            "from": start.isoformat(),
            "to": end.isoformat(),
            "granularity": granularity,
            "events": len(rows),
            "priced_events": len(rows) - unpriced_events,
            "unpriced_events": unpriced_events,
            "credits_complete": unpriced_events == 0,
            "credit_status": "complete" if unpriced_events == 0 else "partial",
            "credits_micro": (
                priced_credits_micro if unpriced_events == 0 else None
            ),
            "priced_credits_micro": priced_credits_micro,
            "tokens": tokens,
            **_cache_metrics(**_provider_cache_tokens(rows)),
            **_worker_cache_metrics(rows),
            "breakdown": [
                breakdown[key] for key in sorted(breakdown)
            ],
        }

    @staticmethod
    def _dimension_snapshots(
        rows: list[dict[str, Any]],
        key: str,
        *,
        secondary_key: str | None = None,
    ) -> list[dict[str, Any]]:
        grouped: dict[tuple[str, ...], list[dict[str, Any]]] = defaultdict(list)
        for row in rows:
            values = [str(row.get(key) or "unknown")]
            if secondary_key is not None:
                values.append(str(row.get(secondary_key) or "unknown"))
            grouped[tuple(values)].append(row)

        result = []
        for values, grouped_rows in grouped.items():
            unpriced_events = sum(
                row["credits_micro"] is None for row in grouped_rows
            )
            priced_credits_micro = sum(
                int(row["credits_micro"])
                for row in grouped_rows
                if row["credits_micro"] is not None
            )
            item: dict[str, Any] = {
                key: values[0],
                "events": len(grouped_rows),
                "priced_events": len(grouped_rows) - unpriced_events,
                "unpriced_events": unpriced_events,
                "credits_complete": unpriced_events == 0,
                "credit_status": "complete" if unpriced_events == 0 else "partial",
                "credits_micro": (
                    priced_credits_micro if unpriced_events == 0 else None
                ),
                "priced_credits_micro": priced_credits_micro,
                "tokens": {
                    field: sum(int(row[field] or 0) for row in grouped_rows)
                    for field in TOKEN_FIELDS
                },
            }
            if secondary_key is not None:
                item[secondary_key] = values[1]
            item.update(_cache_metrics(**_provider_cache_tokens(grouped_rows)))
            result.append(item)
        return sorted(
            result,
            key=lambda item: (-item["events"], str(item.get(key, "")), str(item.get(secondary_key or "", ""))),
        )

    @staticmethod
    def _period_bounds(
        occurred_at: datetime,
        granularity: UsageGranularity,
        bucket_minutes: int = 5,
    ) -> tuple[datetime, datetime]:
        if granularity == "five_minute":
            minute = (occurred_at.minute // bucket_minutes) * bucket_minutes
            period_start = occurred_at.replace(
                minute=minute, second=0, microsecond=0
            )
            return period_start, period_start + timedelta(minutes=bucket_minutes)
        period_start = occurred_at.replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        if granularity == "week":
            period_start -= timedelta(days=period_start.weekday())
            return period_start, period_start + timedelta(days=7)
        return period_start, period_start + timedelta(days=1)



    def close(self) -> None:
        if self._quota_service is not None:
            self._quota_service.close()
        if self._owns_engine:
            self._engine.dispose()
