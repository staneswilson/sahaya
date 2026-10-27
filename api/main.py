import logging
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import asdict
from typing import Literal

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from api.agents.answer import AnswerService
from api.config import get_settings
from api.lang import Lang
from api.llm import LLMError

log = logging.getLogger("sahaya")


class AskRequest(BaseModel):
    question: str = Field(min_length=2, max_length=1000)
    lang: Lang | None = Field(
        default=None, description="Answer language; detected from the question when omitted"
    )


class CitationOut(BaseModel):
    n: int
    title: str
    url: str
    kind: Literal["document", "live"] = "document"
    section: str | None = None
    publisher: str | None = None
    published_date: str | None = None
    retrieved_at: str | None = None


class AskResponse(BaseModel):
    lang: Lang
    answer: str
    refused: bool
    citations: list[CitationOut]
    disclaimer: str
    text: str
    tools_used: list[str]
    timings_ms: dict[str, int]


ServiceFactory = Callable[[], AsyncIterator[AnswerService]]


@asynccontextmanager
async def default_service() -> AsyncIterator[AnswerService]:
    from psycopg_pool import AsyncConnectionPool

    from api.aws_secrets import load_ssm_secrets
    from api.db import configure_async
    from api.llm import get_llm
    from api.rag.embeddings import get_embedder
    from api.rag.search import PgHybridRetriever

    if load_ssm_secrets():  # AWS: secrets arrive as SSM parameter names
        get_settings.cache_clear()
    settings = get_settings()
    pool = AsyncConnectionPool(
        settings.database_url, configure=configure_async, min_size=1, max_size=5, open=False
    )
    await pool.open(wait=False)
    try:
        retriever = PgHybridRetriever(
            pool,
            get_embedder(settings),
            candidates=settings.retrieval_candidates,
            top_k=settings.retrieval_top_k,
            rrf_k=settings.rrf_k,
        )
        translator = None
        if settings.answer_strategy == "translate":
            from api.translate import get_translator

            translator = get_translator()
        toolbox = None
        if settings.mcp_server_url:
            from api.tools.mcp import MCPToolbox

            toolbox = MCPToolbox(settings.mcp_server_url)
        yield AnswerService(
            retriever,
            get_llm(settings),
            toolbox=toolbox,
            strategy=settings.answer_strategy,
            translator=translator,
        )
    finally:
        await pool.close()


def create_app(service_factory: ServiceFactory = default_service) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        async with service_factory() as service:
            app.state.service = service
            yield

    app = FastAPI(title="Sahaya API", version="0.1.0", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=get_settings().cors_origins,
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type"],
    )

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/ask", response_model=AskResponse)
    async def ask(body: AskRequest, request: Request) -> AskResponse:
        service: AnswerService = request.app.state.service
        try:
            result = await service.answer(body.question.strip(), body.lang)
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
        )

    return app


app = create_app()
