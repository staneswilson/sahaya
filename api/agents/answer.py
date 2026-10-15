"""Phase 1 single-agent pipeline: retrieve, answer only from sources, guard, cite."""

import time
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Literal

import anyio

from api.agents.guard import DISCLAIMERS, REFUSALS, enforce_citations
from api.agents.prompts import build_system_prompt, build_user_prompt
from api.lang import Lang, detect_language
from api.llm import LLM, Message
from api.rag.search import RetrievedChunk, Retriever
from api.translate import Translator, translate_preserving_citations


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
    lang: Lang
    answer: str
    refused: bool
    citations: list[Citation]
    disclaimer: str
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
    def __init__(
        self,
        retriever: Retriever,
        llm: LLM,
        *,
        strategy: Literal["direct", "translate"] = "direct",
        translator: Translator | None = None,
    ) -> None:
        if strategy == "translate" and translator is None:
            raise ValueError("the translate strategy needs a translator")
        self.retriever = retriever
        self.llm = llm
        self.strategy = strategy
        self.translator = translator

    async def answer(self, question: str, lang: Lang | None = None) -> Answer:
        lang = lang or detect_language(question)
        timings: dict[str, int] = {}

        def refusal() -> Answer:
            return Answer(
                question,
                lang,
                REFUSALS[lang],
                refused=True,
                citations=[],
                disclaimer=DISCLAIMERS[lang],
                timings_ms=timings,
            )

        t0 = time.perf_counter()
        # BGE-M3 is cross-lingual: a Malayalam question retrieves English chunks too.
        chunks = await self.retriever.search(question)
        timings["retrieve"] = _ms(t0)
        if not chunks:
            return refusal()

        translate = lang == "ml" and self.strategy == "translate"
        t1 = time.perf_counter()
        response = await self.llm.complete(
            [
                Message("system", build_system_prompt("en" if translate else lang)),
                Message("user", build_user_prompt(question, chunks)),
            ]
        )
        timings["generate"] = _ms(t1)

        guarded = enforce_citations(response.text, n_sources=len(chunks))
        if guarded.refused:
            return refusal()

        text = guarded.text
        if translate:
            assert self.translator is not None
            t2 = time.perf_counter()
            text = await anyio.to_thread.run_sync(
                translate_preserving_citations, text, self.translator
            )
            timings["translate"] = _ms(t2)

        citations = [_citation(n, chunks[n - 1]) for n in sorted(guarded.cited)]
        return Answer(
            question,
            lang,
            text,
            refused=False,
            citations=citations,
            disclaimer=DISCLAIMERS[lang],
            timings_ms=timings,
        )


def _ms(start: float) -> int:
    return round((time.perf_counter() - start) * 1000)
