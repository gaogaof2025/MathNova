"""Resolve follow-up references without exposing personal records to the gate."""

import re
from server.modules.personalization.extractor import ask
from server.modules.personalization.schemas import policy


async def query_for(question, history):
    try:
        result = await ask(
            "recall_gate",
            {"question": question[:1500], "recent": history},
            policy.gate_tokens,
            timeout=2.5,
        )
        if type(result.get("recall")) is not bool:
            raise ValueError("Missing gate decision")
        query = result.get("query")
        return (
            (
                query[:500]
                if isinstance(query, str) and query.strip()
                else question[:500]
            )
            if result["recall"]
            else None
        )
    except Exception:
        return (
            question[:500]
            if re.search("之前|上次|以前|错题|我总|我常|我的薄弱|我学过", question)
            else None
        )
