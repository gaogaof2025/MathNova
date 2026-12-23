"""Version-checked pgvector index. Only MySQL supplies text and validity."""

import json
from functools import lru_cache

import httpx
from sqlalchemy import text
from server.infrastructure.config.settings import settings
from server.infrastructure.database.postgres.documents import _engine
from server.infrastructure.network.outbound import OutboundNetworkPolicy
from server.modules.documents.repository import _owner_lock
from server.modules.retrieval.embeddings import API_URL, embed
from .forgetting import active, freshness, frequency


@lru_cache(maxsize=1)
def index():
    return _engine(settings.NLP_AGENT_RAG_DATABASE_URL.get_secret_value())


def vector(content):
    key = (
        settings.NLP_AGENT_RAG_EMBEDDING_API_KEY.get_secret_value().strip()
        or settings.QWEN_API_KEY.strip()
    )
    proxy = OutboundNetworkPolicy.from_environment().proxy_for_url(API_URL)
    with httpx.Client(
        timeout=httpx.Timeout(5, connect=2), trust_env=False, proxy=proxy
    ) as client:
        return embed(client, key, [content[:3000]])[0]


def sync(scope, mid, revision, data):
    db = index()
    embedding = vector(data["content"]) if active(data) else None
    params = dict(u=scope.user_id, w=scope.workspace_id, id=mid, v=revision)
    with db.begin() as c:
        digest = _owner_lock(c, scope.user_id)
        if c.scalar(
            text("SELECT 1 FROM rag_deleted_owners WHERE owner_digest=:d"),
            {"d": digest},
        ):
            return
        # A later forget may already have deleted the vector while embedding ran.
        # Recheck under the same owner lock as the account cleanup outbox.
        from server.modules.personalization.jobs import engine

        with engine().connect() as mysql:
            latest = mysql.scalar(
                text("""SELECT revision FROM nlp_memory_documents
                    WHERE id=:id AND user_id=:u AND workspace_id=:w AND scope='learning'"""),
                params,
            )
        if latest != revision:
            return
        if embedding is None:
            c.execute(
                text("""DELETE FROM student_memory_vectors WHERE owner_user_id=:u AND workspace_id=:w
                               AND memory_id=:id AND revision<=:v"""),
                params,
            )
            return
        c.execute(
            text("""INSERT INTO student_memory_vectors(owner_user_id,workspace_id,memory_id,revision,embedding)
            VALUES(:u,:w,:id,:v,CAST(:embedding AS vector))
            ON CONFLICT(owner_user_id,workspace_id,memory_id) DO UPDATE SET revision=excluded.revision,
            embedding=excluded.embedding WHERE student_memory_vectors.revision<=excluded.revision"""),
            {**params, "embedding": json.dumps(embedding)},
        )


def similar(scope, query, records, threshold, limit):
    ids = [mid for mid, d in records.items() if active(d)]
    if not ids:
        return []
    params = dict(
        u=scope.user_id,
        w=scope.workspace_id,
        ids=ids,
        embedding=json.dumps(vector(query)),
        limit=limit,
        threshold=threshold,
    )
    with index().connect() as c:
        rows = c.execute(
            text("""SELECT memory_id,revision,1-(embedding <=> CAST(:embedding AS vector)) AS sim
            FROM student_memory_vectors WHERE owner_user_id=:u AND workspace_id=:w AND memory_id=ANY(:ids)
            AND 1-(embedding <=> CAST(:embedding AS vector)) >= :threshold ORDER BY sim DESC,memory_id LIMIT :limit"""),
            params,
        )
        return [
            (mid, sim)
            for mid, version, sim in rows
            if mid in records and records[mid]["revision"] == version
        ]


def ranked(records, matches, limit):
    def score(pair):
        mid, similarity = pair
        data = records[mid]
        return (
            0.5 * similarity
            + 0.2 * data["importance"]
            + 0.2 * freshness(data)
            + 0.1 * frequency(data)
        )

    return [mid for mid, _ in sorted(matches, key=score, reverse=True)[:limit]]
