"""Recall one latest conversation summary by exact cosine similarity."""

from collections import OrderedDict
from hashlib import sha256
from threading import Lock

import httpx
import numpy as np

from server.infrastructure.config.settings import settings
from server.infrastructure.network.outbound import OutboundNetworkPolicy
from server.modules.retrieval.embeddings import API_URL, BATCH_SIZE, embed

# Cache only derived vectors, keyed by owner, conversation and summary version.
# The database remains authoritative for existence, ownership and content.
_CACHE_LIMIT = 2048
_cache = OrderedDict()
_lock = Lock()


def _unit(vector):
    array = np.asarray(vector, dtype=np.float64)
    return array / np.linalg.norm(array)


def _key(scope, session_id, summary):
    digest = sha256(summary["content"].encode("utf8")).hexdigest()
    return scope.user_id, scope.workspace_id, session_id, summary["revision"], digest


def best(scope, question, summaries, threshold=0.6):
    """Return the best conversation ID, or None if none qualifies."""
    if not summaries or not question.strip():
        return None

    vectors = {}
    missing = []
    for session_id, summary in summaries.items():
        key = _key(scope, session_id, summary)
        with _lock:
            cached = _cache.get(key)
            if cached is not None:
                _cache.move_to_end(key)
        if cached is None:
            missing.append((session_id, key, summary["content"]))
        else:
            vectors[session_id] = cached

    api_key = (settings.NLP_AGENT_RAG_EMBEDDING_API_KEY.get_secret_value().strip()
               or settings.QWEN_API_KEY.strip())
    proxy = OutboundNetworkPolicy.from_environment().proxy_for_url(API_URL)
    with httpx.Client(timeout=httpx.Timeout(5, connect=2), trust_env=False, proxy=proxy) as client:
        # Include the query in the first batch to avoid a separate network call.
        first_batch = missing[:BATCH_SIZE - 1]
        values = embed(client, api_key, [question[:1500], *(entry[2] for entry in first_batch)])
        query = _unit(values[0])
        batches = [(first_batch, values[1:])]
        for start in range(BATCH_SIZE - 1, len(missing), BATCH_SIZE):
            batch = missing[start:start + BATCH_SIZE]
            batches.append((batch, embed(client, api_key, [entry[2] for entry in batch])))
        for batch, values in batches:
            for (session_id, key, _), vector in zip(batch, values, strict=True):
                unit = _unit(vector)
                vectors[session_id] = unit
                with _lock:
                    _cache[key] = unit
                    _cache.move_to_end(key)
                    while len(_cache) > _CACHE_LIMIT:
                        _cache.popitem(last=False)

    winner = None
    highest = threshold
    for session_id in sorted(vectors):
        similarity = float(np.dot(query, vectors[session_id]))
        if similarity >= threshold and (winner is None or similarity > highest):
            winner, highest = session_id, similarity
    return winner
