"""Retrieval agent: combines pgvector hybrid search and Neo4j GraphRAG."""

import logging

import anyio

from api.agents.contracts import RouterOutput, SourceItem
from api.rag.graph import GraphRetriever, NoGraph
from api.rag.search import RetrievedChunk, Retriever

log = logging.getLogger("sahaya.agents.retrieval")


def chunk_to_source(chunk: RetrievedChunk) -> SourceItem:
    return SourceItem(
        kind="document",
        title=chunk.title,
        url=chunk.source_url,
        content=chunk.text,
        section=chunk.section,
        publisher=chunk.publisher,
        published_date=chunk.published_date.isoformat() if chunk.published_date else None,
        retrieved_at=chunk.retrieved_at.isoformat() if chunk.retrieved_at else None,
    )


class RetrievalAgent:
    """Runs hybrid vector+FTS retrieval and (for location/multi-hop) Neo4j GraphRAG."""

    def __init__(self, retriever: Retriever, graph: GraphRetriever | None = None) -> None:
        self._retriever = retriever
        self._graph = graph or NoGraph()

    async def retrieve(self, query: str, route: RouterOutput) -> list[SourceItem]:
        chunks: list[RetrievedChunk] = []
        graph_sources: list[SourceItem] = []

        async def _run_rag() -> None:
            nonlocal chunks
            if route.needs_rag:
                chunks = await self._retriever.search(query)

        async def _run_graph() -> None:
            nonlocal graph_sources
            if route.needs_graph:
                try:
                    graph_sources = await self._graph.query(
                        district=route.district,
                        taluk=route.taluk,
                        hazards=route.hazards,
                        intent=route.intent,
                    )
                except Exception as exc:
                    log.warning("GraphRAG query failed; continuing with vector RAG: %s", exc)
                    graph_sources = []

        async with anyio.create_task_group() as tg:
            tg.start_soon(_run_rag)
            tg.start_soon(_run_graph)

        return [chunk_to_source(c) for c in chunks] + graph_sources
