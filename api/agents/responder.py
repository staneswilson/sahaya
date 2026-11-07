"""Responder agent: drafts a cited answer strictly from numbered SourceItems."""

from api.agents.contracts import RouterOutput, SourceItem
from api.agents.prompts import build_system_prompt
from api.lang import Lang
from api.llm import LLM, Message


def format_source_item(n: int, item: SourceItem) -> str:
    attrs = [f'id="{n}"', f'kind="{item.kind}"', f'title="{item.title}"']
    if item.section:
        attrs.append(f'section="{item.section}"')
    if item.publisher:
        attrs.append(f'publisher="{item.publisher}"')
    if item.published_date:
        attrs.append(f'published="{item.published_date}"')
    if item.retrieved_at:
        attrs.append(f'fetched_at="{item.retrieved_at}"')
    if item.stale:
        attrs.append('stale="true"')
    if item.experimental:
        attrs.append('experimental="true"')
    return f"<source {' '.join(attrs)}>\n{item.content}\n</source>"


def build_responder_prompt(
    question: str,
    sources: list[SourceItem],
    *,
    memory_summary: str | None = None,
) -> str:
    blocks = "\n\n".join(format_source_item(i, s) for i, s in enumerate(sources, start=1))
    mem_block = (
        f"USER CONTEXT (non-authoritative preference): {memory_summary}\n\n"
        if memory_summary
        else ""
    )
    return f"{mem_block}SOURCES:\n{blocks or '(none found)'}\n\nQUESTION: {question}"


class ResponderAgent:
    """Drafts a concise, source-grounded answer with [n] citations."""

    def __init__(self, llm: LLM) -> None:
        self._llm = llm

    async def draft(
        self,
        question: str,
        sources: list[SourceItem],
        route: RouterOutput,
        *,
        target_lang: Lang | None = None,
    ) -> str:
        if not sources:
            return "NO_ANSWER"
        lang = target_lang or route.lang
        messages = [
            Message("system", build_system_prompt(lang)),
            Message(
                "user",
                build_responder_prompt(question, sources, memory_summary=route.memory_summary),
            ),
        ]
        response = await self._llm.complete(messages, temperature=0.0)
        return response.text
