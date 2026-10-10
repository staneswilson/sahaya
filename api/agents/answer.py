"""Phase 1 single-agent pipeline: retrieve, answer only from sources, guard, cite."""

import time
from dataclasses import dataclass, field
from datetime import date, datetime

from api.agents.guard import DISCLAIMER, REFUSAL, enforce_citations
from api.agents.prompts import SYSTEM_PROMPT, build_user_prompt
from api.llm import LLM, Message
from api.rag.search import RetrievedChunk, Retriever


@dataclass
class Citation:
    n: int
    title: str
    url: str
    section: str | None = None
    publisher: str | None = None
    published_date: date | None = None
    retrieved_at: datetime | None = None


@dataclass
class Answer:
    question: str
    answer: str
    refused: bool
    citations: list[Citation]
    disclaimer: str = DISCLAIMER
    timings_ms: dict[str, int] = field(default_factory=dict)

    @property
    def text(self) -> str:
        """Plain-text rendering for chat clients: answer, sources, disclaimer."""
        lines = [self.answer]
        if self.citations:
            lines.append("")
            lines.extend(f"[{c.n}] {c.title}: {c.url}" for c in self.citations)
        lines.extend(["", self.disclaimer])
        return "\n".join(lines)


def _citation(n: int, chunk: RetrievedChunk) -> Citation:
    return Citation(
        n=n,
        title=chunk.title,
        url=chunk.source_url,
        section=chunk.section,
        publisher=chunk.publisher,
        published_date=chunk.published_date,
        retrieved_at=chunk.retrieved_at,
    )


class AnswerService:
    def __init__(self, retriever: Retriever, llm: LLM) -> None:
        self.retriever = retriever
        self.llm = llm

    async def answer(self, question: str) -> Answer:
        timings: dict[str, int] = {}
        t0 = time.perf_counter()
        chunks = await self.retriever.search(question)
        timings["retrieve"] = _ms(t0)

        if not chunks:
            return Answer(question, REFUSAL, refused=True, citations=[], timings_ms=timings)

        t1 = time.perf_counter()
        response = await self.llm.complete(
            [
                Message("system", SYSTEM_PROMPT),
                Message("user", build_user_prompt(question, chunks)),
            ]
        )
        timings["generate"] = _ms(t1)

        guarded = enforce_citations(response.text, n_sources=len(chunks))
        if guarded.refused:
            return Answer(question, REFUSAL, refused=True, citations=[], timings_ms=timings)

        citations = [_citation(n, chunks[n - 1]) for n in sorted(guarded.cited)]
        return Answer(
            question, guarded.text, refused=False, citations=citations, timings_ms=timings
        )


def _ms(start: float) -> int:
    return round((time.perf_counter() - start) * 1000)
