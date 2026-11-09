"""Standalone ASGI entrypoint for the Retrieval A2A service."""

import os
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI
from psycopg_pool import AsyncConnectionPool

from api.agents.a2a import RetrievalAgentExecutor, build_a2a_app, retrieval_agent_card
from api.agents.contracts import RouterOutput, SourceItem
from api.agents.retrieval import RetrievalAgent
from api.aws_secrets import load_ssm_secrets
from api.config import get_settings
from api.db import configure_async
from api.rag.embeddings import get_embedder
from api.rag.graph import GraphRetriever, Neo4jGraphRetriever, NoGraph
from api.rag.search import PgHybridRetriever, Retriever


class _LazyRetrievalAgent:
    """Delegates to the lifespan-initialized RetrievalAgent."""

    def __init__(self) -> None:
        self.delegate: RetrievalAgent | None = None

    async def retrieve(self, query: str, route: RouterOutput) -> list[SourceItem]:
        if self.delegate is None:
            raise RuntimeError("retrieval agent not initialized")
        return await self.delegate.retrieve(query, route)


def create_retrieval_a2a_app(
    *,
    retriever: Retriever | None = None,
    graph: GraphRetriever | None = None,
) -> FastAPI:
    base_url = os.environ.get("RETRIEVAL_A2A_PUBLIC_URL", "http://retrieval:8002")
    lazy = _LazyRetrievalAgent()
    if retriever is not None:
        lazy.delegate = RetrievalAgent(retriever, graph=graph)

    app = build_a2a_app(
        retrieval_agent_card(base_url),
        RetrievalAgentExecutor(lazy),  # type: ignore[arg-type]
    )

    @asynccontextmanager
    async def _lifespan(_: FastAPI):
        if retriever is not None:
            yield
            return

        if load_ssm_secrets():
            get_settings.cache_clear()
        settings = get_settings()
        pool = AsyncConnectionPool(
            settings.database_url, configure=configure_async, min_size=1, max_size=4, open=False
        )
        await pool.open(wait=False)
        neo_graph: Any = graph or (
            Neo4jGraphRetriever(
                settings.neo4j_uri,
                settings.neo4j_user,
                settings.neo4j_password.get_secret_value(),
            )
            if settings.neo4j_uri and settings.neo4j_user and settings.neo4j_password
            else NoGraph()
        )
        try:
            lazy.delegate = RetrievalAgent(
                PgHybridRetriever(
                    pool,
                    get_embedder(settings),
                    candidates=settings.retrieval_candidates,
                    top_k=settings.retrieval_top_k,
                    rrf_k=settings.rrf_k,
                ),
                graph=neo_graph,
            )
            yield
        finally:
            if hasattr(neo_graph, "close"):
                await neo_graph.close()
            await pool.close()

    app.router.lifespan_context = _lifespan
    return app


app = create_retrieval_a2a_app()
