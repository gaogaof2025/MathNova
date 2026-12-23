"""Group new observations, citing only active, same-category sources."""

import time
from collections import defaultdict
from server.modules.personalization.schemas import policy
from server.modules.personalization.extractor import ask
from server.modules.personalization.evidence import PRIVATE
from .forgetting import active


def group(records):
    pending = defaultdict(list)
    for mid, d in records.items():
        if active(d) and not d.get("source_ids") and not d.get("reflected_at"):
            pending[d["category"]].append(mid)
    eligible = [ids for ids in pending.values() if len(ids) >= policy.reflection_group]
    if not eligible:
        return []
    ids = max(eligible, key=len)
    last = max((d.get("reflected_at", 0) for d in records.values()), default=0)
    since = last or min(records[mid]["confirmed_at"] for mid in ids)
    if (
        sum(map(len, pending.values())) >= policy.reflection_count
        or time.time() - since >= policy.reflection_days * 86400
    ):
        return ids[:30]
    return []


async def reflect(records, ids):
    data = await ask(
        "reflect",
        [{"id": mid, "content": records[mid]["content"]} for mid in ids],
        policy.reflect_tokens,
    )
    results = []
    for item in data["items"][:3]:
        sources = set(item["source_ids"])
        content = item["content"].strip()
        if (
            2 <= len(sources)
            and sources <= set(ids)
            and 2 <= len(content) <= 240
            and not PRIVATE.search(content)
        ):
            results.append((content, sorted(sources)))
    return results
