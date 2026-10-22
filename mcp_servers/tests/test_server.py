"""The tools as an MCP client sees them, through an in-process MCP session."""

import json

import pytest
from mcp import Client

from mcp_servers.server import build_server

EXPECTED_TOOLS = {
    "get_district_alerts",
    "get_river_levels",
    "find_relief_camps",
    "estimate_cyclone_intensity",
}


@pytest.mark.anyio
async def test_server_lists_all_tools(fresh_cache) -> None:
    async with Client(build_server(fresh_cache)) as client:
        tools = (await client.list_tools()).tools
    assert {t.name for t in tools} == EXPECTED_TOOLS
    assert all(t.description for t in tools)


@pytest.mark.anyio
async def test_call_tool_over_mcp(fresh_cache) -> None:
    async with Client(build_server(fresh_cache)) as client:
        result = await client.call_tool("get_district_alerts", {"district": "Thrissur"})
    assert not result.is_error
    payload = result.structured_content or json.loads(result.content[0].text)
    assert payload["alerts"][0]["level"] == "red"
    assert payload["source_url"] == "https://example.gov.in/alerts"
