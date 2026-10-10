"""Test doubles for the retriever and the LLM."""

from api.llm import LLMResponse, Message, ToolSpec
from api.rag.search import RetrievedChunk


def chunk(n: int, text: str, *, lang: str = "en") -> RetrievedChunk:
    return RetrievedChunk(
        id=n,
        doc_id=f"doc-{n}",
        text=text,
        lang=lang,
        title=f"Guideline {n}",
        section="Do's",
        source_url=f"https://example.gov.in/doc-{n}",
        publisher="NDMA",
    )


class FakeRetriever:
    def __init__(self, chunks: list[RetrievedChunk]) -> None:
        self.chunks = chunks
        self.queries: list[str] = []

    async def search(self, query: str) -> list[RetrievedChunk]:
        self.queries.append(query)
        return self.chunks


class FakeLLM:
    """Replays scripted responses and records every call it receives."""

    name = "fake"

    def __init__(self, *responses: LLMResponse | str) -> None:
        self.responses = [LLMResponse(r) if isinstance(r, str) else r for r in responses]
        self.calls: list[tuple[list[Message], list[ToolSpec] | None]] = []

    async def complete(
        self, messages: list[Message], *, tools: list[ToolSpec] | None = None, temperature=0.0
    ) -> LLMResponse:
        self.calls.append((list(messages), tools))
        if not self.responses:
            raise AssertionError("FakeLLM ran out of scripted responses")
        return self.responses.pop(0)
