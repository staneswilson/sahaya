"""Hybrid retrieval: pgvector cosine top-N + Postgres full-text top-N, fused with RRF."""

import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Protocol

import anyio
import numpy as np
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from api.rag.embeddings import Embedder

_WORD = re.compile(r"[\wഀ-ൿ‌‍]+")


@dataclass
class RetrievedChunk:
    id: int
    doc_id: str
    text: str
    lang: str
    title: str
    section: str | None
    source_url: str
    publisher: str | None = None
    published_date: date | None = None
    retrieved_at: datetime | None = None
    score: float = 0.0
    ranks: dict[str, int] = field(default_factory=dict)


class Retriever(Protocol):
    async def search(self, query: str) -> list[RetrievedChunk]: ...


def reciprocal_rank_fusion(
    rankings: dict[str, Sequence[int]], *, k: int = 60, top_n: int = 6
) -> list[tuple[int, float, dict[str, int]]]:
    """Merge ranked id lists. score(id) = sum over lists of 1 / (k + rank), rank from 1.

    Returns (id, score, {list_name: rank}) for the best `top_n` ids. Ties keep
    the order in which ids were first seen, so the result is deterministic.
    """
    scores: dict[int, float] = {}
    ranks: dict[int, dict[str, int]] = {}
    for name, ids in rankings.items():
        for rank, item in enumerate(ids, start=1):
            scores[item] = scores.get(item, 0.0) + 1.0 / (k + rank)
            ranks.setdefault(item, {})[name] = rank
    ordered = sorted(scores, key=lambda i: scores[i], reverse=True)
    return [(i, scores[i], ranks[i]) for i in ordered[:top_n]]


def to_or_tsquery(question: str) -> str | None:
    """'What to do in a flood?' -> 'what | to | do | in | a | flood'.

    Questions rarely share every word with the answer, so terms are OR-ed and
    ts_rank_cd does the ordering. Only word characters survive, which keeps
    the string safe for to_tsquery.
    """
    words = _WORD.findall(question.lower())
    return " | ".join(dict.fromkeys(words)) or None


_VECTOR_SQL = """
SELECT id FROM chunks
WHERE superseded_at IS NULL
ORDER BY embedding <=> %(embedding)s
LIMIT %(limit)s
"""

# Each chunk was indexed with the config for its own language, so the query is
# parsed with both configs and either may match.
_FULLTEXT_SQL = """
WITH q AS (
    SELECT to_tsquery('english', %(query)s) AS en, to_tsquery('simple', %(query)s) AS ml
)
SELECT id FROM chunks, q
WHERE superseded_at IS NULL AND (fts @@ q.en OR fts @@ q.ml)
ORDER BY ts_rank_cd(fts, q.en) + ts_rank_cd(fts, q.ml) DESC
LIMIT %(limit)s
"""

_HYDRATE_SQL = """
SELECT id, doc_id, text, lang, title, section, source_url, publisher, published_date,
       retrieved_at
FROM chunks WHERE id = ANY(%(ids)s)
"""


class PgHybridRetriever:
    def __init__(
        self,
        pool: AsyncConnectionPool,
        embedder: Embedder,
        *,
        candidates: int = 20,
        top_k: int = 6,
        rrf_k: int = 60,
    ) -> None:
        self._pool = pool
        self._embedder = embedder
        self._candidates = candidates
        self._top_k = top_k
        self._rrf_k = rrf_k

    async def search(self, query: str) -> list[RetrievedChunk]:
        (vector,) = await anyio.to_thread.run_sync(self._embedder.embed, [query])
        embedding = np.asarray(vector, dtype=np.float32)
        tsquery = to_or_tsquery(query)

        async with self._pool.connection() as conn:
            cur = await conn.execute(
                _VECTOR_SQL, {"embedding": embedding, "limit": self._candidates}
            )
            vector_ids = [row[0] for row in await cur.fetchall()]
            text_ids: list[int] = []
            if tsquery:
                cur = await conn.execute(
                    _FULLTEXT_SQL, {"query": tsquery, "limit": self._candidates}
                )
                text_ids = [row[0] for row in await cur.fetchall()]

            fused = reciprocal_rank_fusion(
                {"vector": vector_ids, "fulltext": text_ids}, k=self._rrf_k, top_n=self._top_k
            )
            if not fused:
                return []
            async with conn.cursor(row_factory=dict_row) as dict_cur:
                await dict_cur.execute(_HYDRATE_SQL, {"ids": [i for i, _, _ in fused]})
                rows = {row["id"]: row for row in await dict_cur.fetchall()}

        return [
            RetrievedChunk(**rows[i], score=score, ranks=ranks)
            for i, score, ranks in fused
            if i in rows
        ]
