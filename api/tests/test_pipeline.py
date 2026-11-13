from datetime import UTC, datetime, timedelta

import httpx
import pytest

from api.agents.a2a import (
    A2ALiveDataClient,
    A2ARetrievalClient,
    LiveDataAgentExecutor,
    RetrievalAgentExecutor,
    build_a2a_app,
    live_data_agent_card,
    retrieval_agent_card,
)
from api.agents.contracts import SourceItem
from api.agents.live_data import LiveDataAgent
from api.agents.pipeline import SahayaPipeline
from api.agents.retrieval import RetrievalAgent
from api.memory import InMemoryUserMemory
from api.rag.embeddings import HashEmbedder
from api.telemetry import InMemoryTelemetry
from api.tests.fakes import FakeLLM, FakeRetriever, chunk
from api.tools.mcp import MCPToolbox
from mcp_servers.common.cache import LiveCache
from mcp_servers.server import build_server
from mcp_servers.tests.conftest import FETCHED_AT, FIXTURES


class FakeGraph:
    def __init__(self, items: list[SourceItem]) -> None:
        self.items = items
        self.calls: list[dict] = []

    async def query(self, **kwargs) -> list[SourceItem]:
        self.calls.append(kwargs)
        return self.items


@pytest.mark.anyio
async def test_full_pipeline_with_memory_graph_mcp_and_verifier() -> None:
    embedder = HashEmbedder()
    memory = InMemoryUserMemory(embedder)
    await memory.set_consent("u1", True)
    await memory.remember("u1", "district", "Thrissur")

    telemetry = InMemoryTelemetry()
    cache = LiveCache(FIXTURES, now=lambda: FETCHED_AT + timedelta(hours=1))
    toolbox = MCPToolbox(build_server(cache))
    graph = FakeGraph(
        [
            SourceItem(
                kind="graph",
                title="Graph: alert-covered camps · Thrissur · Chalakudy",
                url="https://sdma.kerala.gov.in/camps",
                content=(
                    '{"camp_name": "Test Camp A (school hall)", '
                    '"taluk": "Chalakudy", "alert_level": "red"}'
                ),
                retrieved_at=datetime.now(UTC).isoformat(),
            )
        ]
    )

    llm = FakeLLM(
        # 1) Responder draft
        "A red alert is active in Thrissur and Test Camp A is open in Chalakudy [2][3].",
        # 2) Verifier judge
        '{"verdicts": [{"index": 0, "supported": true}]}',
    )

    pipeline = SahayaPipeline(
        FakeRetriever([chunk(1, "During a red alert move to relief camps.")]),
        llm,
        toolbox=toolbox,
        graph=graph,
        memory=memory,
        query_logger=telemetry,
    )

    res = await pipeline.run("Which open camps are under red alert?", user_id="u1")
    assert not res.answer.refused
    assert "Test Camp A" in res.answer.answer
    assert "get_district_alerts" in res.answer.tools_used
    assert any(s.agent == "verifier" for s in res.trace)
    assert len(graph.calls) == 1 and graph.calls[0]["district"] == "Thrissur"
    assert len(telemetry.entries) == 1

    # /forget wipes user memory deterministically without calling LLM.
    forget_res = await pipeline.run("/forget", user_id="u1")
    assert forget_res.memory_deleted is True
    assert (await memory.recall("u1", "x")).should_ask_consent is True


@pytest.mark.anyio
async def test_a2a_round_trip_for_retrieval_and_live_data() -> None:
    cache = LiveCache(FIXTURES, now=lambda: FETCHED_AT + timedelta(hours=1))
    toolbox = MCPToolbox(build_server(cache))

    ret_app = build_a2a_app(
        retrieval_agent_card("http://retrieval.local"),
        RetrievalAgentExecutor(RetrievalAgent(FakeRetriever([chunk(1, "Keep dry.")]))),
    )
    live_app = build_a2a_app(
        live_data_agent_card("http://live.local"),
        LiveDataAgentExecutor(LiveDataAgent(toolbox=toolbox)),
    )

    ret_http = httpx.AsyncClient(
        transport=httpx.ASGITransport(app=ret_app), base_url="http://retrieval.local"
    )
    live_http = httpx.AsyncClient(
        transport=httpx.ASGITransport(app=live_app), base_url="http://live.local"
    )
    try:
        llm = FakeLLM(
            "Keep dry [1]. Red alert in Thrissur [2].",
            '{"verdicts": [{"index": 0, "supported": true}, {"index": 1, "supported": true}]}',
        )
        pipeline = SahayaPipeline(
            FakeRetriever([]),
            llm,
            retrieval_client=A2ARetrievalClient("http://retrieval.local", httpx_client=ret_http),
            live_data_client=A2ALiveDataClient("http://live.local", httpx_client=live_http),
        )
        res = await pipeline.run("Is there a red alert in Thrissur today?")
        assert not res.answer.refused
        assert "get_district_alerts" in res.answer.tools_used
        assert len(res.answer.citations) == 2
    finally:
        await ret_http.aclose()
        await live_http.aclose()
