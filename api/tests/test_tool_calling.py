"""The answer loop with live-data tools, using the real MCP server in-process."""

from datetime import timedelta

import pytest

from api.agents.answer import MAX_TOOL_ROUNDS, AnswerService
from api.llm import LLMResponse, ToolCall
from api.tests.fakes import FakeLLM, FakeRetriever, chunk
from api.tools import NoTools
from api.tools.mcp import MCPToolbox
from mcp_servers.common.cache import LiveCache
from mcp_servers.server import build_server
from mcp_servers.tests.conftest import FETCHED_AT, FIXTURES


@pytest.fixture
def toolbox() -> MCPToolbox:
    cache = LiveCache(FIXTURES, now=lambda: FETCHED_AT + timedelta(hours=1))
    return MCPToolbox(build_server(cache))


def call(name: str, **arguments) -> LLMResponse:
    return LLMResponse("", [ToolCall(f"id-{name}", name, arguments)])


@pytest.mark.anyio
async def test_live_alert_is_fetched_and_cited(toolbox: MCPToolbox) -> None:
    llm = FakeLLM(
        call("get_district_alerts", district="Thrissur"),
        "A red alert for extremely heavy rainfall is in force in Thrissur [2].",
    )
    service = AnswerService(
        FakeRetriever([chunk(1, "Red alert means take action.")]), llm, toolbox=toolbox
    )

    result = await service.answer("Is there a red alert in Thrissur today?")

    assert not result.refused
    assert result.tools_used == ["get_district_alerts"]
    (citation,) = result.citations
    assert citation.kind == "live"
    assert citation.url == "https://example.gov.in/alerts"
    assert citation.retrieved_at is not None

    # The model was offered the MCP tools and got the result back as source [2].
    _, first_tools = llm.calls[0]
    assert {t.name for t in first_tools} >= {"get_district_alerts", "find_relief_camps"}
    tool_message = llm.calls[1][0][-1]
    assert tool_message.role == "tool"
    assert tool_message.content.startswith('<source id="2" kind="live"')
    assert '"level": "red"' in tool_message.content


@pytest.mark.anyio
async def test_tool_loop_is_bounded(toolbox: MCPToolbox) -> None:
    looping = [call("get_river_levels", station="Periyar") for _ in range(MAX_TOOL_ROUNDS)]
    llm = FakeLLM(*looping, "NO_ANSWER")
    service = AnswerService(FakeRetriever([]), llm, toolbox=toolbox)

    result = await service.answer("River level?")

    assert result.refused
    assert len(llm.calls) == MAX_TOOL_ROUNDS + 1
    assert llm.calls[-1][1] is None  # final round: no tools offered


@pytest.mark.anyio
async def test_unreachable_mcp_server_degrades_to_documents() -> None:
    toolbox = MCPToolbox("http://127.0.0.1:9/mcp", timeout_s=1)
    llm = FakeLLM("Move to higher ground [1].")
    service = AnswerService(FakeRetriever([chunk(1, "Move up.")]), llm, toolbox=toolbox)

    result = await service.answer("Flood, what now?")

    assert not result.refused
    assert llm.calls[0][1] is None or llm.calls[0][1] == []


@pytest.mark.anyio
async def test_no_documents_and_no_tools_refuses_without_llm() -> None:
    llm = FakeLLM()
    result = await AnswerService(FakeRetriever([]), llm, toolbox=NoTools()).answer("hello?")
    assert result.refused and llm.calls == []
