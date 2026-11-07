"""Live-data agent: calls MCP tools and normalises results into numbered SourceItems."""

import json
import logging
from typing import Any

from api.agents.contracts import RouterOutput, SourceItem
from api.llm import LLM, Message, ToolSpec
from api.tools import NoTools, Toolbox, ToolResult

log = logging.getLogger("sahaya.agents.live_data")

MAX_TOOL_ROUNDS = 3

_TOOL_SYSTEM = (
    "Select and invoke the appropriate live-data tools to answer the user's disaster query. "
    "Do not guess parameters not present in the query or context. When done, reply with DONE."
)


def tool_result_to_source(result: ToolResult) -> SourceItem:
    args = ", ".join(f"{v}" for v in result.arguments.values() if v is not None)
    payload = result.payload
    return SourceItem(
        kind="live",
        title=f"Live data: {result.name}({args})",
        url=result.source_url,
        content=json.dumps(payload, ensure_ascii=False),
        publisher=payload.get("source"),
        retrieved_at=result.fetched_at,
        stale=bool(payload.get("stale", False)),
        experimental=bool(payload.get("experimental", False)),
    )


class LiveDataAgent:
    """Calls sahaya-live MCP tools directly from routed entities or via bounded tool calling."""

    def __init__(self, toolbox: Toolbox | None = None, llm: LLM | None = None) -> None:
        self._toolbox = toolbox or NoTools()
        self._llm = llm

    async def fetch(self, question: str, route: RouterOutput) -> tuple[list[SourceItem], list[str]]:
        if not route.needs_live:
            return [], []

        tools = await self._toolbox.list_tools()
        if not tools:
            return [], []

        tool_names = {t.name for t in tools}
        calls: list[tuple[str, dict[str, Any]]] = []

        if route.district and "get_district_alerts" in tool_names:
            calls.append(("get_district_alerts", {"district": route.district}))
        if (
            route.intent in ("location", "multi_hop")
            and route.district
            and "find_relief_camps" in tool_names
        ):
            args: dict[str, Any] = {"district": route.district}
            if route.taluk:
                args["taluk"] = route.taluk
            calls.append(("find_relief_camps", args))
        if route.station and "get_river_levels" in tool_names:
            calls.append(("get_river_levels", {"station": route.station}))

        sources: list[SourceItem] = []
        used: list[str] = []

        if calls:
            for name, args in calls:
                res = await self._toolbox.call(name, args)
                used.append(name)
                sources.append(tool_result_to_source(res))
            return sources, used

        # Fall back to LLM tool selection if entities were ambiguous (e.g. cyclone features).
        if self._llm is not None:
            sources, used = await self._llm_tool_loop(question, route, tools)
        return sources, used

    async def _llm_tool_loop(
        self, question: str, route: RouterOutput, tools: list[ToolSpec]
    ) -> tuple[list[SourceItem], list[str]]:
        context = f"Context: {route.memory_summary}\n" if route.memory_summary else ""
        messages = [
            Message("system", _TOOL_SYSTEM),
            Message("user", f"{context}Question: {question}"),
        ]
        sources: list[SourceItem] = []
        used: list[str] = []
        for _ in range(MAX_TOOL_ROUNDS):
            response = await self._llm.complete(messages, tools=tools, temperature=0.0)
            if not response.tool_calls:
                break
            messages.append(Message("assistant", response.text, tool_calls=response.tool_calls))
            for call in response.tool_calls:
                result = await self._toolbox.call(call.name, call.arguments)
                used.append(call.name)
                sources.append(tool_result_to_source(result))
                messages.append(
                    Message(
                        "tool",
                        json.dumps(result.payload, ensure_ascii=False),
                        tool_call_id=call.id,
                        name=call.name,
                    )
                )
        return sources, used
