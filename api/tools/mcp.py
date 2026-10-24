"""Toolbox backed by an MCP server (Streamable HTTP URL, or an in-process server in tests)."""

import json
import logging
from typing import Any

from mcp import Client

from api.llm import ToolSpec
from api.tools import ToolResult

log = logging.getLogger("sahaya.tools")


class MCPToolbox:
    def __init__(self, server: Any, *, timeout_s: float = 15.0) -> None:
        """`server` is anything mcp.Client accepts: a URL such as
        http://mcp:8001/mcp, or an MCPServer instance for in-process use."""
        self._server = server
        self._timeout_s = timeout_s
        self._tools: list[ToolSpec] | None = None

    async def list_tools(self) -> list[ToolSpec]:
        if self._tools is None:
            try:
                async with Client(self._server, read_timeout_seconds=self._timeout_s) as client:
                    listed = (await client.list_tools()).tools
            except Exception as exc:  # the answer can still be given from documents
                log.warning("MCP server unavailable, answering without tools: %s", exc)
                return []
            self._tools = [
                ToolSpec(name=t.name, description=t.description or "", parameters=t.input_schema)
                for t in listed
            ]
        return self._tools

    async def call(self, name: str, arguments: dict[str, Any]) -> ToolResult:
        try:
            async with Client(self._server, read_timeout_seconds=self._timeout_s) as client:
                result = await client.call_tool(name, arguments)
        except Exception as exc:
            log.warning("MCP tool %s failed: %s", name, exc)
            return ToolResult(name, arguments, {"error": f"tool call failed: {exc}"}, True)

        payload = result.structured_content
        if payload is None:
            text = "".join(getattr(c, "text", "") for c in result.content)
            try:
                payload = json.loads(text)
            except json.JSONDecodeError:
                payload = {"text": text}
        return ToolResult(name, arguments, payload, is_error=bool(result.is_error))
