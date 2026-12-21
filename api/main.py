"""FastAPI gateway: /ask, /session, /memory/*, /internal/ingest/document, and /graphql."""

import hmac
import logging
import os
import secrets
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import asdict
from datetime import date
from pathlib import Path
from typing import Any, Literal

import anyio
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from api.agents.answer import Answer, AnswerService
from api.agents.pipeline import PipelineResult, SahayaPipeline
from api.config import Settings, get_settings
from api.graphql import create_graphql_router
from api.lang import Lang
from api.llm import LLMError
from api.memory import (
    NoMemory,
    PgMemoryStore,
    new_anonymous_user_id,
    sign_user_id,
    verify_user_token,
)
from api.telemetry import InMemoryTelemetry, PgTelemetry

log = logging.getLogger("sahaya")
if not logging.getLogger().handlers:
    logging.basicConfig(
        level=os.environ.get("LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )

_EPHEMERAL_SECRET = secrets.token_hex(32)


class AskRequest(BaseModel):
    question: str = Field(min_length=2, max_length=1000)
    lang: Lang | None = Field(
        default=None, description="Answer language; detected from the question when omitted"
    )
    user_id: str | None = Field(
        default=None,
        description=(
            "Bot-scoped user id (requires X-Sahaya-Bot-Secret); web clients use X-Sahaya-User-Token"
        ),
    )
    include_trace: bool = False


class CitationOut(BaseModel):
    n: int
    title: str
    url: str
    kind: Literal["document", "live"] = "document"
    section: str | None = None
    publisher: str | None = None
    published_date: str | None = None
    retrieved_at: str | None = None


class AgentStepOut(BaseModel):
    agent: str
    input_summary: dict[str, Any]
    output_summary: dict[str, Any]
    duration_ms: int
    status: str


class AskResponse(BaseModel):
    lang: Lang
    answer: str
    refused: bool
    citations: list[CitationOut]
    disclaimer: str
    text: str
    tools_used: list[str]
    timings_ms: dict[str, int]
    consent_prompt: str | None = None
    memory_deleted: bool = False
    trace: list[AgentStepOut] | None = None


class ConsentRequest(BaseModel):
    consented: bool
    user_id: str | None = None


class SessionResponse(BaseModel):
    user_token: str


class LiveFeedIn(BaseModel):
    """A live cache in the shape the MCP tools read (mcp_servers/common/cache.py)."""

    source: dict[str, str]
    fetched_at: str
    records: list[dict[str, Any]]


class IngestDocumentRequest(BaseModel):
    doc_id: str = Field(min_length=1, max_length=120)
    title: str = Field(min_length=1, max_length=300)
    publisher: str = Field(min_length=1, max_length=120)
    lang: Lang
    source_url: str = Field(min_length=8, max_length=1000)
    text: str = Field(min_length=1)
    section: str | None = None
    published_date: date | None = None
    retrieved_at: str | None = None
    hazards: list[str] = Field(default_factory=list)


ServiceType = SahayaPipeline | AnswerService
ServiceFactory = Callable[[], AsyncIterator[ServiceType]]


def _memory_secret(settings: Settings) -> str:
    if settings.memory_secret is not None:
        return settings.memory_secret.get_secret_value()
    return _EPHEMERAL_SECRET


def _resolve_user_id(
    settings: Settings,
    *,
    user_token: str | None,
    body_user_id: str | None,
    bot_secret: str | None,
) -> str | None:
    if user_token:
        uid = verify_user_token(user_token, _memory_secret(settings))
        if uid is None:
            raise HTTPException(401, "Invalid user session token.")
        return uid
    if body_user_id:
        expected = settings.bot_secret.get_secret_value() if settings.bot_secret else None
        if not expected or not bot_secret or not hmac.compare_digest(bot_secret, expected):
            raise HTTPException(403, "Bot authentication required for explicit user_id.")
        return body_user_id
    return None


@asynccontextmanager
async def default_service() -> AsyncIterator[SahayaPipeline]:
    from psycopg_pool import AsyncConnectionPool

    from api.agents.a2a import (
        A2ALiveDataClient,
        A2ARetrievalClient,
        InProcessLiveDataClient,
        InProcessRetrievalClient,
    )
    from api.agents.live_data import LiveDataAgent
    from api.agents.retrieval import RetrievalAgent
    from api.agents.router import RouterAgent
    from api.aws_secrets import load_ssm_secrets
    from api.db import configure_async
    from api.llm import get_llm
    from api.rag.embeddings import get_embedder
    from api.rag.graph import Neo4jGraphRetriever, NoGraph
    from api.rag.search import PgHybridRetriever

    if load_ssm_secrets():  # AWS: secrets arrive as SSM parameter names
        get_settings.cache_clear()
    settings = get_settings()
    pool = AsyncConnectionPool(
        settings.database_url, configure=configure_async, min_size=1, max_size=5, open=False
    )
    await pool.open(wait=False)
    graph: Any = NoGraph()
    if settings.neo4j_uri and settings.neo4j_user and settings.neo4j_password:
        graph = Neo4jGraphRetriever(
            settings.neo4j_uri,
            settings.neo4j_user,
            settings.neo4j_password.get_secret_value(),
        )
    try:
        embedder = get_embedder(settings)
        retriever = PgHybridRetriever(
            pool,
            embedder,
            candidates=settings.retrieval_candidates,
            top_k=settings.retrieval_top_k,
            rrf_k=settings.rrf_k,
        )
        llm = get_llm(settings)
        translator = None
        if settings.answer_strategy == "translate":
            from api.translate import get_translator

            translator = get_translator()

        toolbox = None
        if settings.mcp_server_url:
            from api.tools.mcp import MCPToolbox

            toolbox = MCPToolbox(settings.mcp_server_url)

        retrieval_client = (
            A2ARetrievalClient(settings.retrieval_a2a_url)
            if settings.agent_transport == "a2a" and settings.retrieval_a2a_url
            else InProcessRetrievalClient(RetrievalAgent(retriever, graph=graph))
        )
        live_data_client = (
            A2ALiveDataClient(settings.live_data_a2a_url)
            if settings.agent_transport == "a2a" and settings.live_data_a2a_url
            else InProcessLiveDataClient(LiveDataAgent(toolbox=toolbox, llm=llm))
        )
        memory = PgMemoryStore(pool, embedder) if settings.memory_enabled else NoMemory()
        telemetry = PgTelemetry(
            pool,
            live_dir=Path(settings.live_data_dir),
            live_s3_uri=settings.live_data_s3_uri,
            live_backend=settings.live_data_backend,
        )
        pipeline = SahayaPipeline(
            retriever,
            llm,
            toolbox=toolbox,
            graph=graph,
            retrieval_client=retrieval_client,
            live_data_client=live_data_client,
            router=RouterAgent(llm, use_llm=settings.use_llm_router),
            memory=memory,
            query_logger=telemetry,
            strategy=settings.answer_strategy,
            translator=translator,
        )
        pipeline._dashboard_store = telemetry  # type: ignore[attr-defined]
        pipeline._db_pool = pool  # type: ignore[attr-defined]
        pipeline._embedder = embedder  # type: ignore[attr-defined]
        yield pipeline
    finally:
        if hasattr(graph, "close"):
            await graph.close()
        await pool.close()


def create_app(service_factory: ServiceFactory = default_service) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        async with service_factory() as service:
            app.state.service = service
            app.state.dashboard_store = getattr(service, "_dashboard_store", InMemoryTelemetry())
            yield

    app = FastAPI(title="Sahaya API", version="0.2.0", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=get_settings().cors_origins,
        allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
        allow_headers=[
            "Content-Type",
            "X-Sahaya-User-Token",
            "X-Sahaya-Bot-Secret",
            "X-Sahaya-Ingest-Secret",
        ],
    )
    app.include_router(create_graphql_router(), prefix="/graphql")

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/session", response_model=SessionResponse)
    def create_session() -> SessionResponse:
        settings = get_settings()
        uid = new_anonymous_user_id()
        return SessionResponse(user_token=sign_user_id(uid, _memory_secret(settings)))

    @app.post("/ask", response_model=AskResponse)
    async def ask(
        body: AskRequest,
        request: Request,
        x_sahaya_user_token: str | None = Header(default=None),
        x_sahaya_bot_secret: str | None = Header(default=None),
    ) -> AskResponse:
        settings = get_settings()
        user_id = _resolve_user_id(
            settings,
            user_token=x_sahaya_user_token,
            body_user_id=body.user_id,
            bot_secret=x_sahaya_bot_secret,
        )
        service: ServiceType = request.app.state.service
        try:
            if isinstance(service, SahayaPipeline):
                pr: PipelineResult = await service.run(
                    body.question.strip(), body.lang, user_id=user_id
                )
                result: Answer = pr.answer
                consent_prompt = pr.consent_prompt
                memory_deleted = pr.memory_deleted
                trace = (
                    [AgentStepOut(**step.to_dict()) for step in pr.trace]
                    if body.include_trace
                    else None
                )
            else:
                result = await service.answer(body.question.strip(), body.lang)
                consent_prompt = None
                memory_deleted = False
                trace = None
        except LLMError as exc:
            log.warning("llm failure: %s", exc)
            raise HTTPException(503, "The language model is unavailable; try again.") from exc

        return AskResponse(
            lang=result.lang,
            answer=result.answer,
            refused=result.refused,
            citations=[
                CitationOut(
                    **{
                        k: (v.isoformat() if hasattr(v, "isoformat") else v)
                        for k, v in asdict(c).items()
                    }
                )
                for c in result.citations
            ],
            disclaimer=result.disclaimer,
            text=result.text,
            tools_used=result.tools_used,
            timings_ms=result.timings_ms,
            consent_prompt=consent_prompt,
            memory_deleted=memory_deleted,
            trace=trace,
        )

    @app.post("/memory/consent")
    async def set_memory_consent(
        body: ConsentRequest,
        request: Request,
        x_sahaya_user_token: str | None = Header(default=None),
        x_sahaya_bot_secret: str | None = Header(default=None),
    ) -> dict[str, bool]:
        settings = get_settings()
        user_id = _resolve_user_id(
            settings,
            user_token=x_sahaya_user_token,
            body_user_id=body.user_id,
            bot_secret=x_sahaya_bot_secret,
        )
        if not user_id:
            raise HTTPException(401, "User session token or bot secret is required.")
        service: ServiceType = request.app.state.service
        memory = getattr(service, "memory", None)
        if memory is None:
            raise HTTPException(501, "Memory store is not enabled.")
        await memory.set_consent(user_id, body.consented)
        return {"consented": body.consented}

    @app.delete("/memory")
    async def forget_memory(
        request: Request,
        user_id: str | None = None,
        x_sahaya_user_token: str | None = Header(default=None),
        x_sahaya_bot_secret: str | None = Header(default=None),
    ) -> dict[str, int | bool]:
        settings = get_settings()
        resolved = _resolve_user_id(
            settings,
            user_token=x_sahaya_user_token,
            body_user_id=user_id,
            bot_secret=x_sahaya_bot_secret,
        )
        if not resolved:
            raise HTTPException(401, "User session token or bot secret is required.")
        service: ServiceType = request.app.state.service
        memory = getattr(service, "memory", None)
        if memory is None:
            return {"deleted": 0, "ok": True}
        deleted = await memory.forget(resolved)
        return {"deleted": deleted, "ok": True}

    @app.post("/internal/ingest/document")
    async def internal_ingest_document(
        body: IngestDocumentRequest,
        request: Request,
        x_sahaya_ingest_secret: str | None = Header(default=None),
    ) -> dict[str, Any]:
        settings = get_settings()
        expected = settings.ingest_secret.get_secret_value() if settings.ingest_secret else None
        if (
            not expected
            or not x_sahaya_ingest_secret
            or not hmac.compare_digest(x_sahaya_ingest_secret, expected)
        ):
            raise HTTPException(403, "Invalid ingest secret.")

        service = request.app.state.service
        pool = getattr(service, "_db_pool", None)
        embedder = getattr(service, "_embedder", None)
        if pool is None or embedder is None:
            raise HTTPException(503, "Database/embedder pool unavailable.")

        import hashlib
        from datetime import datetime

        content_sha256 = hashlib.sha256(body.text.encode("utf-8")).hexdigest()
        async with pool.connection() as conn:
            cur = await conn.execute(
                "SELECT 1 FROM chunks WHERE doc_id = %s AND superseded_at IS NULL "
                "AND content_sha256 = %s LIMIT 1",
                (body.doc_id, content_sha256),
            )
            if await cur.fetchone() is not None:
                # Identical text is already live: no new chunks, no embedding cost.
                return {"doc_id": body.doc_id, "chunks": 0, "unchanged": True}

        from api.rag.chunking import chunk_sections, default_token_counter
        from api.rag.extract import Section
        from api.rag.ingest import ChunkRecord, embed_all

        count_tokens = default_token_counter()
        chunks = chunk_sections(
            [Section(title=body.section, text=body.text)], count_tokens=count_tokens
        )
        retrieved_dt = datetime.fromisoformat(body.retrieved_at) if body.retrieved_at else None
        records = [
            ChunkRecord(
                doc_id=body.doc_id,
                chunk_index=c.index,
                text=c.text,
                lang=body.lang,
                source_url=body.source_url,
                title=body.title,
                section=c.section,
                publisher=body.publisher,
                published_date=body.published_date,
                retrieved_at=retrieved_dt,
                hazards=list(body.hazards),
            )
            for c in chunks
        ]
        if not records:
            return {"doc_id": body.doc_id, "chunks": 0}
        vectors = await anyio.to_thread.run_sync(embed_all, embedder, [r.text for r in records])
        import numpy as np

        async with pool.connection() as conn, conn.transaction():
            await conn.execute(
                "UPDATE chunks SET superseded_at = now() "
                "WHERE doc_id = %s AND superseded_at IS NULL",
                (body.doc_id,),
            )
            async with conn.cursor() as cur:
                await cur.executemany(
                    """
                        INSERT INTO chunks (doc_id, chunk_index, text, embedding, lang, source_url,
                                            title, section, publisher, published_date, retrieved_at,
                                            hazards, content_sha256)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                        """,
                    [
                        (
                            r.doc_id,
                            r.chunk_index,
                            r.text,
                            np.asarray(e, dtype=np.float32),
                            r.lang,
                            r.source_url,
                            r.title,
                            r.section,
                            r.publisher,
                            r.published_date,
                            r.retrieved_at,
                            r.hazards,
                            content_sha256,
                        )
                        for r, e in zip(records, vectors, strict=True)
                    ],
                )
        return {"doc_id": body.doc_id, "chunks": len(records), "superseded_previous": True}

    def _require_ingest_secret(given: str | None) -> None:
        settings = get_settings()
        expected = settings.ingest_secret.get_secret_value() if settings.ingest_secret else None
        if not expected or not given or not hmac.compare_digest(given, expected):
            raise HTTPException(403, "Invalid ingest secret.")

    def _ingest_pool(request: Request):
        pool = getattr(request.app.state.service, "_db_pool", None)
        if pool is None:
            raise HTTPException(503, "Database pool unavailable.")
        return pool

    @app.put("/internal/live/{name}")
    async def internal_put_live_feed(
        name: Literal["alerts", "river_levels", "relief_camps"],
        feed: LiveFeedIn,
        request: Request,
        x_sahaya_ingest_secret: str | None = Header(default=None),
    ) -> dict[str, Any]:
        """Store the current live cache for one feed (LIVE_DATA_BACKEND=postgres)."""
        _require_ingest_secret(x_sahaya_ingest_secret)
        from datetime import datetime

        from psycopg.types.json import Jsonb

        fetched_at = datetime.fromisoformat(feed.fetched_at)
        if fetched_at.tzinfo is None:
            raise HTTPException(422, "fetched_at must include a timezone.")
        async with _ingest_pool(request).connection() as conn:
            await conn.execute(
                """
                INSERT INTO live_feeds (name, payload, fetched_at, updated_at)
                VALUES (%s, %s, %s, now())
                ON CONFLICT (name) DO UPDATE
                    SET payload = EXCLUDED.payload,
                        fetched_at = EXCLUDED.fetched_at,
                        updated_at = now()
                """,
                (name, Jsonb(feed.model_dump()), fetched_at),
            )
        return {"name": name, "records": len(feed.records)}

    @app.get("/internal/raw/{name}/digest")
    async def internal_raw_digest(
        name: str,
        request: Request,
        x_sahaya_ingest_secret: str | None = Header(default=None),
    ) -> dict[str, str]:
        """SHA-256 of the newest raw snapshot of a source, or "" if there is none."""
        _require_ingest_secret(x_sahaya_ingest_secret)
        async with _ingest_pool(request).connection() as conn:
            cur = await conn.execute(
                "SELECT sha256 FROM raw_snapshots WHERE name = %s "
                "ORDER BY fetched_at DESC, id DESC LIMIT 1",
                (name,),
            )
            row = await cur.fetchone()
        return {"digest": row[0] if row else ""}

    @app.post("/internal/raw/{name}")
    async def internal_put_raw_snapshot(
        name: str,
        fetched_at: str,
        ext: str,
        request: Request,
        x_sahaya_ingest_secret: str | None = Header(default=None),
    ) -> dict[str, Any]:
        """Archive the raw bytes of one fetch (request body), keyed by source and time."""
        _require_ingest_secret(x_sahaya_ingest_secret)
        import hashlib
        import re
        from datetime import datetime

        if not re.fullmatch(r"[A-Za-z0-9_.-]{1,120}", name) or not re.fullmatch(
            r"[a-z0-9]{1,10}", ext
        ):
            raise HTTPException(422, "Invalid name or ext.")
        stamp = datetime.fromisoformat(fetched_at)
        if stamp.tzinfo is None:
            raise HTTPException(422, "fetched_at must include a timezone.")
        content = await request.body()
        if not content:
            raise HTTPException(422, "Empty snapshot.")
        if len(content) > 50 * 1024 * 1024:
            raise HTTPException(413, "Snapshot larger than 50 MB.")
        digest = hashlib.sha256(content).hexdigest()
        async with _ingest_pool(request).connection() as conn:
            await conn.execute(
                "INSERT INTO raw_snapshots (name, fetched_at, ext, sha256, content) "
                "VALUES (%s, %s, %s, %s, %s)",
                (name, stamp, ext, digest, content),
            )
        return {"name": name, "sha256": digest, "bytes": len(content)}

    @app.post("/internal/maintenance/purge-memory")
    async def internal_purge_memory(
        request: Request,
        x_sahaya_ingest_secret: str | None = Header(default=None),
    ) -> dict[str, int]:
        settings = get_settings()
        expected = settings.ingest_secret.get_secret_value() if settings.ingest_secret else None
        if (
            not expected
            or not x_sahaya_ingest_secret
            or not hmac.compare_digest(x_sahaya_ingest_secret, expected)
        ):
            raise HTTPException(403, "Invalid ingest secret.")

        service = request.app.state.service
        memory = getattr(service, "memory", None)
        if memory is not None and hasattr(memory, "purge_expired"):
            purged = await memory.purge_expired()
            return {"purged": purged}
        pool = getattr(service, "_db_pool", None)
        if pool is None:
            return {"purged": 0}
        async with pool.connection() as conn:
            cur = await conn.execute(
                "DELETE FROM user_memory "
                "WHERE expires_at <= now() OR updated_at <= now() - interval '90 days'"
            )
            return {"purged": cur.rowcount or 0}

    return app


app = create_app()
