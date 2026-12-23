"""Rerank a bounded batch with the configured cloud service."""

import asyncio
import math
import re

import httpx

from server.infrastructure.network.outbound import OutboundNetworkPolicy

RERANK_MODEL = "qwen3.7-text-rerank"
WORKSPACE_ID = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9-]{0,62}")
RERANK_TIMEOUT_SECONDS = 5


async def rerank(workspace_id: str, api_key: str, query: str, documents: list[str],
                 *, endpoint: str = "", model: str = ""):
    if endpoint or model:
        if not endpoint or not model or not api_key:
            raise ValueError("Custom rerank endpoint, model or key missing")
        try:
            url = httpx.URL(endpoint)
        except httpx.InvalidURL as error:
            raise ValueError("Invalid custom rerank endpoint") from error
        if url.scheme != "https" or not url.host or url.userinfo or url.fragment:
            raise ValueError("Custom rerank endpoint must be an HTTPS URL")
    else:
        if not api_key or not WORKSPACE_ID.fullmatch(workspace_id):
            raise ValueError("Rerank workspace or key missing")
        url = httpx.URL(f"https://{workspace_id}.cn-beijing.maas.aliyuncs.com/compatible-api/v1/reranks")
        model = RERANK_MODEL
    proxy = OutboundNetworkPolicy.from_environment().proxy_for_url(str(url))
    async with asyncio.timeout(RERANK_TIMEOUT_SECONDS):
        async with httpx.AsyncClient(timeout=RERANK_TIMEOUT_SECONDS, trust_env=False, proxy=proxy) as client:
            response = await client.post(
                url,
                headers={"Authorization": "Bearer " + api_key},
                json={"model": model, "query": query, "documents": documents,
                      "top_n": len(documents), "return_documents": False},
            )
            response.raise_for_status()
            rows = response.json()["results"]

    scores = {}
    for row in rows:
        index, score = row["index"], row["relevance_score"]
        if (type(index) is not int or index < 0 or index >= len(documents) or index in scores
                or type(score) not in (int, float) or not math.isfinite(score) or not 0 <= score <= 1):
            raise ValueError("Invalid rerank score or document index")
        scores[index] = float(score)
    if len(scores) != len(documents):
        raise ValueError("Rerank response is incomplete")
    return scores
