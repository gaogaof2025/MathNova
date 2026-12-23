"""Tokenize Chinese and Latin text consistently for PostgreSQL full-text search."""

import re
import unicodedata
import json
from collections import Counter

import jieba


TEXT_VECTOR_SQL = """
    setweight(to_tsvector('simple', :title_terms), 'A') ||
    setweight(to_tsvector('simple', :heading_terms), 'B') ||
    setweight(to_tsvector('simple', :body_terms), 'D')
"""


_TOKEN = re.compile(r"[a-z0-9]+|[\u3400-\u9fff]+")
_NUMBER_REFERENCE = re.compile(r"\d+(?:[./]\d+)+")
_STOP_WORDS = frozenset({
    "的", "是", "了", "和", "与", "在", "这", "那", "吗", "呢", "啊", "请", "我", "你", "帮",
    "一下", "什么", "怎么", "怎样", "如何", "为什么", "能否", "解释", "讲解", "告诉", "可以",
    "帮我", "这题", "一道", "一下子", "第", "章", "节", "页", "题",
    "a", "an", "the", "of", "to", "in", "is", "and", "why", "what", "how", "please",
})


def normalize(text: str) -> str:
    return unicodedata.normalize("NFKC", text).casefold()


def terms(text: str) -> list[str]:
    def number_reference(match):
        value = match[0].replace(".", "dot").replace("/", "slash")
        return f" ref{value} "

    result = []
    source = _NUMBER_REFERENCE.sub(number_reference, normalize(text))
    for token in _TOKEN.findall(source):
        if token.isascii():
            result.append(token)
        else:
            result.extend(jieba.cut_for_search(token, HMM=False))
    return [token for token in result if token not in _STOP_WORDS]


def query_terms(text: str) -> tuple[str, ...]:
    unique = dict.fromkeys(terms(text))
    # Keep exact references even for long queries, then use terms in query order.
    return tuple(sorted(unique, key=lambda word: not word.startswith("ref")))[:64]


def index_terms(filename, heading_path, content):
    title = terms(filename)
    headings = terms(" ".join(heading_path))
    body = terms(content)
    # Represent the existing filename/heading preference as repeated terms.
    # BM25 still uses exact counts and length normalization on this token stream.
    counts = Counter(title * 3 + headings * 2 + body)
    return {"title_terms": " ".join(title), "heading_terms": " ".join(headings),
            "body_terms": " ".join(body), "bm25_terms": json.dumps(counts, ensure_ascii=False),
            "bm25_length": sum(counts.values())}


def keyword_coverage(query: tuple[str, ...], *texts: str) -> float:
    if not query:
        return 0.0
    observed = set(terms("\n".join(texts)))
    return sum(word in observed for word in query) / len(query)
