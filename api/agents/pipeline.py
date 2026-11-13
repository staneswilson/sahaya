"""Phase 2 five-agent pipeline: Router -> Retrieval & LiveData -> Responder -> Verifier.

Logs every agent step with input/output summaries and duration_ms for demos and
observability, integrates opt-in user memory and /forget, and logs anonymized
query telemetry for the volunteer GraphQL dashboard.
"""

import logging
import time
from dataclasses import asdict, dataclass, field
from typing import Any, Literal

import anyio

from api.agents.a2a import (
    InProcessLiveDataClient,
    InProcessRetrievalClient,
    LiveDataClient,
    RetrievalClient,
)
from api.agents.answer import Answer, Citation
from api.agents.contracts import AgentStep, SourceItem
from api.agents.guard import DISCLAIMERS, REFUSALS
from api.agents.live_data import LiveDataAgent
from api.agents.responder import ResponderAgent
from api.agents.retrieval import RetrievalAgent
from api.agents.router import RouterAgent
from api.agents.verifier import VerifierAgent
from api.lang import Lang, detect_language
from api.llm import LLM
from api.memory.store import MemoryStore, NoMemory
from api.rag.graph import GraphRetriever
from api.rag.search import Retriever
from api.tools import Toolbox
from api.translate import Translator, translate_preserving_citations

log = logging.getLogger("sahaya.pipeline")

FORGET_CONFIRMATIONS: dict[Lang, str] = {
    "en": "All remembered preferences (district, language, and household needs) have been deleted.",
    "ml": "ഓർമ്മിച്ചുവെച്ചിരുന്ന എല്ലാ വിവരങ്ങളും (ജില്ല, ഭാഷ, കുടുംബ ആവശ്യങ്ങൾ) നീക്കം ചെയ്തിരിക്കുന്നു.",
}

CONSENT_PROMPTS: dict[Lang, str] = {
    "en": "Can I remember your district and language for next time?",
    "ml": "അടുത്ത തവണത്തേക്കായി നിങ്ങളുടെ ജില്ലയും ഭാഷയും ഞാൻ ഓർമ്മിച്ചുവെക്കട്ടെ?",
}


@dataclass
class PipelineResult:
    answer: Answer
    trace: list[AgentStep] = field(default_factory=list)
    consent_prompt: str | None = None
    memory_deleted: bool = False


def _source_to_citation(n: int, item: SourceItem) -> Citation:
    return Citation(
        n=n,
        title=item.title,
        url=item.url,
        kind="live" if item.kind == "live" else "document",
        section=item.section,
        publisher=item.publisher,
        published_date=None,
        retrieved_at=item.retrieved_at,
    )


class QueryLogger:
    """Optional anonymized query logger protocol (no user_id or PII)."""

    async def log(
        self,
        *,
        question: str,
        lang: Lang,
        intent: str,
        district: str | None,
        refused: bool,
        tools_used: list[str],
        latency_ms: int,
    ) -> None:
        return None


class SahayaPipeline:
    """Orchestrates the 5 agents, A2A/in-process clients, memory, and telemetry."""

    def __init__(
        self,
        retriever: Retriever,
        llm: LLM,
        *,
        toolbox: Toolbox | None = None,
        graph: GraphRetriever | None = None,
        retrieval_client: RetrievalClient | None = None,
        live_data_client: LiveDataClient | None = None,
        router: RouterAgent | None = None,
        verifier: VerifierAgent | None = None,
        responder: ResponderAgent | None = None,
        memory: MemoryStore | None = None,
        query_logger: QueryLogger | None = None,
        strategy: Literal["direct", "translate"] = "direct",
        translator: Translator | None = None,
    ) -> None:
        if strategy == "translate" and translator is None:
            raise ValueError("the translate strategy needs a translator")
        self.router = router or RouterAgent()
        self.retrieval_client = retrieval_client or InProcessRetrievalClient(
            RetrievalAgent(retriever, graph=graph)
        )
        self.live_data_client = live_data_client or InProcessLiveDataClient(
            LiveDataAgent(toolbox=toolbox, llm=llm)
        )
        self.responder = responder or ResponderAgent(llm)
        self.verifier = verifier or VerifierAgent(llm)
        self.memory = memory or NoMemory()
        self.query_logger = query_logger or QueryLogger()
        self.strategy = strategy
        self.translator = translator

    async def answer(
        self,
        question: str,
        lang: Lang | None = None,
        *,
        user_id: str | None = None,
    ) -> Answer:
        return (await self.run(question, lang, user_id=user_id)).answer

    async def run(
        self,
        question: str,
        lang: Lang | None = None,
        *,
        user_id: str | None = None,
    ) -> PipelineResult:
        pipeline_t0 = time.perf_counter()
        timings: dict[str, int] = {}
        trace: list[AgentStep] = []
        tools_used: list[str] = []
        detected_lang = lang or detect_language(question)

        # Deterministic /forget handling before any agent runs.
        if question.strip().lower() == "/forget":
            t_mem = time.perf_counter()
            if user_id:
                await self.memory.forget(user_id)
            dur = _ms(t_mem)
            timings["memory"] = dur
            trace.append(
                AgentStep(
                    agent="memory",
                    input_summary={"action": "forget", "has_user": bool(user_id)},
                    output_summary={"deleted": bool(user_id)},
                    duration_ms=dur,
                )
            )
            return PipelineResult(
                answer=Answer(
                    question=question,
                    lang=detected_lang,
                    answer=FORGET_CONFIRMATIONS[detected_lang],
                    refused=False,
                    citations=[],
                    disclaimer=DISCLAIMERS[detected_lang],
                    tools_used=[],
                    timings_ms=timings,
                ),
                trace=trace,
                memory_deleted=True,
            )

        # Memory recall + consent check (never recalls across users).
        mem_district: str | None = None
        mem_lang: Lang | None = None
        mem_summary: str | None = None
        consent_prompt: str | None = None
        if user_id:
            t_mem = time.perf_counter()
            recalled = await self.memory.recall(user_id, question)
            dur = _ms(t_mem)
            timings["memory"] = dur
            mem_district = recalled.district
            mem_lang = recalled.lang
            mem_summary = recalled.summary
            if recalled.should_ask_consent:
                consent_prompt = CONSENT_PROMPTS[lang or mem_lang or detected_lang]
            trace.append(
                AgentStep(
                    agent="memory",
                    input_summary={"action": "recall", "has_user": True},
                    output_summary={
                        "has_consent": recalled.consented,
                        "recalled_keys": recalled.keys,
                    },
                    duration_ms=dur,
                )
            )

        # 1. Router
        t0 = time.perf_counter()
        route = await self.router.route(
            question,
            lang=lang,
            memory_district=mem_district,
            memory_lang=mem_lang,
            memory_summary=mem_summary,
        )
        timings["router"] = _ms(t0)
        trace.append(
            AgentStep(
                agent="router",
                input_summary={"question_len": len(question), "has_memory": bool(mem_summary)},
                output_summary={
                    "intent": route.intent,
                    "lang": route.lang,
                    "district": route.district,
                    "taluk": route.taluk,
                    "hazards": route.hazards,
                },
                duration_ms=timings["router"],
            )
        )

        async def _finish_refusal(intent: str) -> PipelineResult:
            ans = Answer(
                question=question,
                lang=route.lang,
                answer=REFUSALS[route.lang],
                refused=True,
                citations=[],
                disclaimer=DISCLAIMERS[route.lang],
                tools_used=tools_used,
                timings_ms=timings,
            )
            await self._safe_log_query(
                question=question,
                lang=route.lang,
                intent=intent,
                district=route.district,
                refused=True,
                tools_used=tools_used,
                latency_ms=_ms(pipeline_t0),
            )
            return PipelineResult(answer=ans, trace=trace, consent_prompt=consent_prompt)

        if route.intent == "out_of_scope":
            return await _finish_refusal(route.intent)

        # 2 & 3. Retrieval and LiveData in parallel (over InProcess or A2A HTTP).
        rag_sources: list[SourceItem] = []
        live_sources: list[SourceItem] = []

        async def _run_retrieval() -> None:
            nonlocal rag_sources
            tr = time.perf_counter()
            if route.needs_rag or route.needs_graph:
                rag_sources = await self.retrieval_client.retrieve(question, route)
            dur = _ms(tr)
            timings["retrieve"] = dur
            trace.append(
                AgentStep(
                    agent="retrieval",
                    input_summary={"needs_rag": route.needs_rag, "needs_graph": route.needs_graph},
                    output_summary={"sources_found": len(rag_sources)},
                    duration_ms=dur,
                    status="ok" if (route.needs_rag or route.needs_graph) else "skipped",
                )
            )

        async def _run_live() -> None:
            nonlocal live_sources, tools_used
            tl = time.perf_counter()
            if route.needs_live:
                live_sources, tools_used = await self.live_data_client.fetch(question, route)
            dur = _ms(tl)
            timings["live_data"] = dur
            trace.append(
                AgentStep(
                    agent="live_data",
                    input_summary={"needs_live": route.needs_live, "district": route.district},
                    output_summary={"sources_found": len(live_sources), "tools_used": tools_used},
                    duration_ms=dur,
                    status="ok" if route.needs_live else "skipped",
                )
            )

        async with anyio.create_task_group() as tg:
            tg.start_soon(_run_retrieval)
            tg.start_soon(_run_live)

        sources = rag_sources + live_sources
        if not sources:
            return await _finish_refusal(route.intent)

        # 4. Responder
        translate = route.lang == "ml" and self.strategy == "translate"
        draft_lang: Lang = "en" if translate else route.lang
        t_resp = time.perf_counter()
        draft = await self.responder.draft(question, sources, route, target_lang=draft_lang)
        timings["responder"] = _ms(t_resp)
        trace.append(
            AgentStep(
                agent="responder",
                input_summary={"n_sources": len(sources), "draft_lang": draft_lang},
                output_summary={"draft_len": len(draft)},
                duration_ms=timings["responder"],
            )
        )

        # 5. Verifier
        t_ver = time.perf_counter()
        verified = await self.verifier.verify(draft, sources)
        timings["verifier"] = _ms(t_ver)
        trace.append(
            AgentStep(
                agent="verifier",
                input_summary={"draft_len": len(draft), "n_sources": len(sources)},
                output_summary={
                    "refused": verified.refused,
                    "cited": verified.cited,
                    "dropped_count": len(verified.dropped),
                    "used_llm": verified.used_llm,
                },
                duration_ms=timings["verifier"],
            )
        )
        if verified.refused:
            return await _finish_refusal(route.intent)

        final_text = verified.text
        if translate:
            assert self.translator is not None
            t_tr = time.perf_counter()
            final_text = await anyio.to_thread.run_sync(
                translate_preserving_citations, final_text, self.translator
            )
            timings["translate"] = _ms(t_tr)

        citations = [_source_to_citation(n, sources[n - 1]) for n in sorted(verified.cited)]
        ans = Answer(
            question=question,
            lang=route.lang,
            answer=final_text,
            refused=False,
            citations=citations,
            disclaimer=DISCLAIMERS[route.lang],
            tools_used=tools_used,
            timings_ms=timings,
        )

        # Store explicitly stated district/lang/household needs if user has already consented.
        if user_id:
            await self.memory.maybe_capture_from_turn(
                user_id, question=question, district=route.district, lang=route.lang
            )

        await self._safe_log_query(
            question=question,
            lang=route.lang,
            intent=route.intent,
            district=route.district,
            refused=False,
            tools_used=tools_used,
            latency_ms=_ms(pipeline_t0),
        )
        log.info(
            "sahaya_trace %s",
            [asdict(step) for step in trace],
        )
        return PipelineResult(answer=ans, trace=trace, consent_prompt=consent_prompt)

    async def _safe_log_query(self, **kwargs: Any) -> None:
        try:
            await self.query_logger.log(**kwargs)
        except Exception as exc:
            log.warning("query logging failed: %s", exc)


def _ms(start: float) -> int:
    return round((time.perf_counter() - start) * 1000)
