"""Standalone ASGI entrypoint for the Live-Data A2A service."""

import contextlib
import os

from fastapi import FastAPI

from api.agents.a2a import LiveDataAgentExecutor, build_a2a_app, live_data_agent_card
from api.agents.live_data import LiveDataAgent
from api.config import get_settings
from api.llm import LLM, get_llm
from api.tools import NoTools, Toolbox
from api.tools.mcp import MCPToolbox


def create_live_data_a2a_app(
    *,
    toolbox: Toolbox | None = None,
    llm: LLM | None = None,
) -> FastAPI:
    settings = get_settings()
    base_url = os.environ.get("LIVE_DATA_A2A_PUBLIC_URL", "http://live-data:8003")
    resolved_toolbox = toolbox or (
        MCPToolbox(settings.mcp_server_url) if settings.mcp_server_url else NoTools()
    )
    resolved_llm = llm
    if resolved_llm is None:
        with contextlib.suppress(RuntimeError):
            resolved_llm = get_llm(settings)
    agent = LiveDataAgent(toolbox=resolved_toolbox, llm=resolved_llm)
    return build_a2a_app(live_data_agent_card(base_url), LiveDataAgentExecutor(agent))


app = create_live_data_a2a_app()
