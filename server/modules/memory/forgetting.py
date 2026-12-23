"""Memory validity, access-independent age, and retention policy."""

from datetime import date, datetime, timezone
from math import exp


def active(data):
    return data.get("status") == "active" and (
        not data.get("deadline") or data["deadline"] >= date.today().isoformat()
    )


def freshness(data):
    age = datetime.now(timezone.utc).timestamp() - data["confirmed_at"]
    return exp(-0.01 * max(0, age / 86400))


def frequency(data):
    return min(data.get("access_count", 0) / 10, 1)


def retention(data):
    return 0.6 * data["importance"] + 0.3 * freshness(data) + 0.1 * frequency(data)


def retirements(records, capacity):
    invalid = {
        mid: "expired"
        for mid, data in records.items()
        if data.get("status") == "active" and not active(data)
    }
    live = [mid for mid, data in records.items() if active(data)]
    for mid in sorted(live, key=lambda mid: retention(records[mid]))[
        : max(0, len(live) - capacity)
    ]:
        invalid[mid] = "expired"
    for mid in live:
        if any(
            parent in invalid or not active(records.get(parent, {}))
            for parent in records[mid].get("source_ids", [])
        ):
            invalid[mid] = "superseded"
    return invalid
