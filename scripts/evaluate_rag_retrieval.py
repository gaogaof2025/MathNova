"""Compare RRF and final reranking on labelled learning-document chunks."""

import argparse
import asyncio
import json
from pathlib import Path
from statistics import mean
from time import perf_counter
from uuid import UUID

from pydantic import BaseModel, Field, TypeAdapter

from server.infrastructure.config.settings import settings
from server.modules.retrieval.retrieval import RESULT_LIMIT, Retrieval, pack_results
from server.modules.retrieval.search_repository import SearchRepository
from server.modules.documents.repository import DocumentRepository


class ExpectedChunk(BaseModel):
    document_id: UUID
    ordinal: int = Field(ge=0)


class Case(BaseModel):
    query: str = Field(min_length=1, max_length=2000)
    expected: list[ExpectedChunk] = Field(min_length=1)


def measure(keys, expected):
    relevant = [index for index, key in enumerate(keys, 1) if key in expected]
    return {"recall_at_5": len(set(keys) & expected) / len(expected),
            "first_relevant_rank": relevant[0] if relevant else None}


async def evaluate(retrieval, scope, cases):
    rows = []
    for index, case in enumerate(cases, 1):
        expected = {(str(hit.document_id), hit.ordinal) for hit in case.expected}
        started = perf_counter()
        candidates = await retrieval.recall(scope, case.query)
        recalled = perf_counter()
        mode, ranked = await retrieval.rank(case.query, candidates)
        hits = pack_results(ranked, str(index))
        finished = perf_counter()
        before = measure([(str(hit.document_id), hit.ordinal) for hit in candidates[:RESULT_LIMIT]], expected)
        after = measure([(hit["document_id"], hit["ordinal"]) for hit in hits], expected)
        rows.append({"case": index, "mode": mode, "rrf": before, "final": after,
                     "recall_ms": round((recalled - started) * 1000, 1),
                     "total_ms": round((finished - started) * 1000, 1)})
    return {
        "cases": rows,
        "cloud_reranked_cases": sum(row["mode"] == "reranked" for row in rows),
        "mean_recall_at_5": {stage: mean(row[stage]["recall_at_5"] for row in rows) for stage in ("rrf", "final")},
        "mean_recall_ms": mean(row["recall_ms"] for row in rows),
        "mean_total_ms": mean(row["total_ms"] for row in rows),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cases", type=Path, help="JSON array of query and expected document_id/ordinal pairs")
    parser.add_argument("--user", required=True, help="ID of the owner of the labelled learning documents")
    parser.add_argument("--workspace", required=True)
    args = parser.parse_args()
    cases = TypeAdapter(list[Case]).validate_json(args.cases.read_bytes())
    if not cases:
        parser.error("At least one labelled query is required")
    dsn = settings.NLP_AGENT_RAG_DATABASE_URL.get_secret_value().strip()
    if not dsn:
        parser.error("Configure the learning-document PostgreSQL URL first")
    repository = DocumentRepository(dsn)
    try:
        report = asyncio.run(evaluate(
            Retrieval(SearchRepository(repository.engine), settings),
            {"owner": args.user, "workspace": args.workspace, "document": None, "page": None}, cases,
        ))
        print(json.dumps(report, ensure_ascii=True, indent=2))
    finally:
        repository.close()


if __name__ == "__main__":
    main()
