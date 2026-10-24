"""Live-data tools the answering LLM may call (served by the sahaya-live MCP server)."""

from dataclasses import dataclass
from typing import Any, Protocol

from api.llm import ToolSpec


@dataclass
class ToolResult:
    name: str
    arguments: dict[str, Any]
    payload: dict[str, Any]
    is_error: bool = False

    @property
    def source_url(self) -> str:
        return str(self.payload.get("source_url") or "")

    @property
    def fetched_at(self) -> str | None:
        return self.payload.get("fetched_at")


class Toolbox(Protocol):
    async def list_tools(self) -> list[ToolSpec]: ...

    async def call(self, name: str, arguments: dict[str, Any]) -> ToolResult: ...


class NoTools:
    """Used when no MCP server is configured: the LLM simply gets no tools."""

    async def list_tools(self) -> list[ToolSpec]:
        return []

    async def call(self, name: str, arguments: dict[str, Any]) -> ToolResult:
        return ToolResult(name, arguments, {"error": "no tools are configured"}, is_error=True)
