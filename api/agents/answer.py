"""Phase 1 single-agent pipeline: retrieve, let the LLM call live-data tools,
answer only from the numbered sources, guard, cite."""

import json
import time
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Literal

import anyio

from api.agents.guard import DISCLAIMERS, REFUSALS, enforce_citations
from api.agents.prompts import build_system_prompt, build_user_prompt, format_tool_source
from api.lang import Lang, detect_language
from api.llm import LLM, Message
from api.rag.search import RetrievedChunk, Retriever
from api.tools import NoTools, Toolbox, ToolResult
from api.translate import Translator, translate_preserving_citations

MAX_TOOL_ROUNDS = 3


@dataclass
class Citation:
    n: int
    title: str
    url: str
    kind: Literal["document", "live"] = "document"
    section: str | None = None
    publisher: str | None = None
    published_date: date | None = None
    retrieved_at: datetime | str | None = None


@dataclass
class Answer:
    question: str
    lang: Lang
    answer: str
    refused: bool
    citations: list[Citation]
    disclaimer: str
    tools_used: list[str] = field(default_factory=list)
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


def _document_citation(n: int, chunk: RetrievedChunk) -> Citation:
    return Citation(
        n=n,
        title=chunk.title,
        url=chunk.source_url,
        section=chunk.section,
        publisher=chunk.publisher,
        published_date=chunk.published_date,
        retrieved_at=chunk.retrieved_at,
    )


def _live_citation(n: int, result: ToolResult) -> Citation:
    args = ", ".join(f"{v}" for v in result.arguments.values())
    return Citation(
        n=n,
        title=f"Live data: {result.name}({args})",
        url=result.source_url,
        kind="live",
        publisher=result.payload.get("source"),
        retrieved_at=result.fetched_at,
    )


class AnswerService:
    def __init__(
        self,
        retriever: Retriever,
        llm: LLM,
        *,
        toolbox: Toolbox | None = None,
        strategy: Literal["direct", "translate"] = "direct",
        translator: Translator | None = None,
    ) -> None:
        if strategy == "translate" and translator is None:
            raise ValueError("the translate strategy needs a translator")
        self.retriever = retriever
        self.llm = llm
        self.toolbox = toolbox or NoTools()
        self.strategy = strategy
        self.translator = translator

    async def answer(self, question: str, lang: Lang | None = None) -> Answer:
        lang = lang or detect_language(question)
        timings: dict[str, int] = {}
        tools_used: list[str] = []

        def refusal() -> Answer:
            return Answer(
                question,
                lang,
                REFUSALS[lang],
                refused=True,
                citations=[],
                disclaimer=DISCLAIMERS[lang],
                tools_used=tools_used,
                timings_ms=timings,
            )

        t0 = time.perf_counter()
        # BGE-M3 is cross-lingual: a Malayalam question retrieves English chunks too.
        chunks = await self.retriever.search(question)
        tools = await self.toolbox.list_tools()
        timings["retrieve"] = _ms(t0)
        if not chunks and not tools:
            return refusal()

        # Sources are numbered in the order the model sees them: chunks first,
        # then each tool result as it arrives.
        sources: list[Citation] = [_document_citation(i, c) for i, c in enumerate(chunks, 1)]
        translate = lang == "ml" and self.strategy == "translate"
        messages = [
            Message("system", build_system_prompt("en" if translate else lang)),
            Message("user", build_user_prompt(question, chunks)),
        ]

        t1 = time.perf_counter()
        for round_ in range(MAX_TOOL_ROUNDS + 1):
            # On the last round tools are withheld so the model has to answer.
            offer = tools if round_ < MAX_TOOL_ROUNDS else None
            response = await self.llm.complete(messages, tools=offer)
            if not response.tool_calls or offer is None:
                break
            messages.append(Message("assistant", response.text, tool_calls=response.tool_calls))
            for call in response.tool_calls:
                result = await self.toolbox.call(call.name, call.arguments)
                tools_used.append(call.name)
                n = len(sources) + 1
                sources.append(_live_citation(n, result))
                messages.append(
                    Message(
                        "tool",
                        format_tool_source(n, call.name, json.dumps(result.payload)),
                        tool_call_id=call.id,
                        name=call.name,
                    )
                )
        timings["generate"] = _ms(t1)

        guarded = enforce_citations(response.text, n_sources=len(sources))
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

        return Answer(
            question,
            lang,
            text,
            refused=False,
            citations=[sources[n - 1] for n in sorted(guarded.cited)],
            disclaimer=DISCLAIMERS[lang],
            tools_used=tools_used,
            timings_ms=timings,
        )


def _ms(start: float) -> int:
    return round((time.perf_counter() - start) * 1000)
