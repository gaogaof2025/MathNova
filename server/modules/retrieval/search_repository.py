"""Scope both retrieval branches to accessible, published document chunks."""

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import text

from .embedding_repository import MODEL
from .repository import RETRIEVAL_READY_SQL
from .terms import TEXT_VECTOR_SQL, index_terms

BM25_K1 = 1.2
BM25_B = 0.75


_JOIN = """
    FROM rag_documents d JOIN rag_index_versions v ON v.document_id=d.id
    JOIN rag_chunks c ON c.version_id=v.id
"""
_SCOPE = f"""
    WHERE d.owner_user_id=:owner AND d.workspace_id=:workspace AND d.status='stored'
      AND ({RETRIEVAL_READY_SQL})
      AND c.security_version=1
      AND (CAST(:document AS uuid) IS NULL OR d.id=CAST(:document AS uuid))
      AND (CAST(:page AS integer) IS NULL OR
           (d.format='pdf' AND :page BETWEEN c.page_start AND c.page_end))
      AND (CAST(:first_ordinal AS integer) IS NULL OR c.ordinal>=:first_ordinal)
      AND (CAST(:last_ordinal AS integer) IS NULL OR c.ordinal<=:last_ordinal)
      AND (CAST(:first_page AS integer) IS NULL OR c.page_end>=:first_page)
      AND (CAST(:last_page AS integer) IS NULL OR c.page_start<=:last_page)
"""

_FIELDS = """
    d.id AS document_id, d.filename, d.format, c.version_id, c.ordinal,
    c.heading_path, c.content, c.line_start, c.line_end, c.page_start, c.page_end
"""


@dataclass(frozen=True)
class Candidate:
    document_id: UUID
    filename: str
    format: str
    version_id: UUID
    ordinal: int
    heading_path: list[str]
    content: str
    line_start: int
    line_end: int
    page_start: int | None
    page_end: int | None
    vector_score: float = 0.0

    @property
    def key(self):
        return self.version_id, self.ordinal


class SearchRepository:
    def __init__(self, engine):
        self.engine = engine

    def documents(self, owner, workspace):
        with self.engine.connect() as conn:
            return conn.execute(text("""
                SELECT id, filename, format, created_at FROM rag_documents
                WHERE owner_user_id=:owner AND workspace_id=:workspace AND status='stored'
                ORDER BY filename, id
            """), {"owner": owner, "workspace": workspace}).all()

    @staticmethod
    def _parameters(scope):
        return {**dict.fromkeys(("first_ordinal", "last_ordinal", "first_page", "last_page")), **scope}

    def chapter_headings(self, scope):
        with self.engine.connect() as conn:
            return conn.execute(text(f"""
                SELECT c.ordinal, c.heading_path {_JOIN} {_SCOPE} ORDER BY c.ordinal
            """), self._parameters(scope)).all()

    def document_index_status(self, scope):
        with self.engine.connect() as conn:
            return conn.execute(text(f"""
                SELECT CASE WHEN ({RETRIEVAL_READY_SQL}) THEN 'ready' END
                FROM rag_documents d JOIN rag_index_versions v ON d.id=v.document_id
                WHERE d.id=:document AND d.owner_user_id=:owner AND d.workspace_id=:workspace
                  AND d.status='stored'
            """), scope).scalar()

    def chapter_chunks(self, scope, limit):
        with self.engine.connect() as conn:
            rows = conn.execute(text(f"""
                SELECT {_FIELDS} {_JOIN} {_SCOPE} ORDER BY c.ordinal LIMIT :limit
            """), {**self._parameters(scope), "limit": limit}).mappings()
            return [Candidate(**row) for row in rows]

    def availability(self, scope):
        with self.engine.connect() as conn:
            ready = conn.execute(text(f"SELECT EXISTS (SELECT 1 {_JOIN} {_SCOPE})"),
                                 self._parameters(scope)).scalar_one()
            return ready, ready

    def keywords(self, scope, query, limit):
        if not query:
            return []
        # The GIN index selects candidates; BM25 scores use exact term counts
        # and aggregate statistics restricted to the same authorized corpus.
        with self.engine.connect() as conn:
            rows = conn.execute(text(f"""
                WITH query_words AS (
                    SELECT DISTINCT term FROM unnest(CAST(:words AS text[])) AS term
                ),
                query_tree AS (
                    SELECT to_tsquery('simple', string_agg(quote_literal(term), ' | ')) AS q
                    FROM query_words
                ),
                corpus AS MATERIALIZED (
                    SELECT c.version_id, c.ordinal, c.bm25_length
                    {_JOIN} {_SCOPE}
                    AND c.bm25_terms IS NOT NULL AND c.bm25_length IS NOT NULL
                ),
                statistics AS (
                    SELECT count(*)::double precision AS n,
                           avg(bm25_length)::double precision AS avgdl
                    FROM corpus
                ),
                matched AS (
                    SELECT c.version_id, c.ordinal, c.bm25_length, q.term,
                           (c.bm25_terms ->> q.term)::double precision AS tf
                    {_JOIN}
                    JOIN corpus eligible ON eligible.version_id=c.version_id AND eligible.ordinal=c.ordinal
                    CROSS JOIN query_words q
                    WHERE c.search_vector @@ (SELECT q FROM query_tree)
                      AND (c.bm25_terms ->> q.term)::integer > 0
                ),
                frequencies AS (
                    SELECT term, count(*)::double precision AS df FROM matched GROUP BY term
                ),
                scores AS (
                    SELECT m.version_id,m.ordinal,
                        sum(ln(1.0 + (s.n - f.df + 0.5) / (f.df + 0.5)) *
                            (m.tf * (:k1 + 1.0)) /
                            (m.tf + :k1 * (1.0 - :b + :b * m.bm25_length /
                                NULLIF(s.avgdl, 0.0)))) AS score
                    FROM matched m JOIN frequencies f ON f.term=m.term
                    CROSS JOIN statistics s
                    GROUP BY m.version_id,m.ordinal
                )
                SELECT {_FIELDS} {_JOIN}
                JOIN scores ON scores.version_id=c.version_id AND scores.ordinal=c.ordinal
                ORDER BY scores.score DESC, c.version_id,c.ordinal
                LIMIT :limit
            """), {**self._parameters(scope), "words": list(query), "limit": limit,
                    "k1": BM25_K1, "b": BM25_B}).mappings()
            return [Candidate(**row) for row in rows]

    def dense(self, scope, vector, limit):
        with self.engine.connect() as conn:
            schema = conn.execute(text("""
                SELECT n.nspname FROM pg_extension e JOIN pg_namespace n ON n.oid=e.extnamespace
                WHERE e.extname='vector'
            """)).scalar_one()
            schema = conn.dialect.identifier_preparer.quote_schema(schema)
            distance = f"(e.embedding OPERATOR({schema}.<=>) CAST(:vector AS {schema}.vector))"
            rows = conn.execute(text(f"""
                SELECT {_FIELDS}, 1-{distance} AS vector_score
                {_JOIN}
                JOIN rag_chunk_embeddings e ON e.version_id=c.version_id
                  AND e.ordinal=c.ordinal AND e.model=:model
                {_SCOPE}
                ORDER BY {distance}, c.version_id,c.ordinal LIMIT :limit
            """), {**self._parameters(scope), "vector": str(vector), "model": MODEL, "limit": limit}).mappings()
            return [Candidate(**row) for row in rows]

    def backfill(self, limit=128):
        with self.engine.begin() as conn:
            rows = conn.execute(text("""
                SELECT c.version_id, c.ordinal, c.content, c.heading_path, d.filename
                FROM rag_chunks c JOIN rag_index_versions v ON v.id=c.version_id
                JOIN rag_documents d ON d.id=v.document_id
                WHERE (c.search_vector IS NULL OR c.bm25_terms IS NULL OR c.bm25_length IS NULL) AND c.security_version=1
                ORDER BY c.version_id,c.ordinal LIMIT :limit FOR UPDATE OF c SKIP LOCKED
            """), {"limit": limit}).mappings().all()
            if rows:
                conn.execute(text(f"""
                    UPDATE rag_chunks SET search_vector={TEXT_VECTOR_SQL},
                        bm25_terms=CAST(:bm25_terms AS jsonb), bm25_length=:bm25_length
                    WHERE version_id=:version_id AND ordinal=:ordinal
                """), [{"version_id": r["version_id"], "ordinal": r["ordinal"],
                        **index_terms(r["filename"], r["heading_path"], r["content"])} for r in rows])
            return len(rows)
