"""A2A protocol integration for Retrieval and Live-Data agents (a2a-sdk 1.4+).

Provides:
- RetrievalAgentExecutor & LiveDataAgentExecutor implementing a2a.server.AgentExecutor
- FastAPI/Starlette A2A server builders (AgentCard + JSON-RPC routes)
- Transport clients supporting both direct in-process calls and HTTP A2A calls
"""

import json
import logging
import uuid
from typing import Any, Protocol

import httpx
from a2a.client.card_resolver import A2ACardResolver
from a2a.client.client import ClientConfig
from a2a.client.client_factory import ClientFactory
from a2a.server.agent_execution import AgentExecutor, RequestContext
from a2a.server.events.event_queue_v2 import EventQueue
from a2a.server.request_handlers.default_request_handler_v2 import DefaultRequestHandlerV2
from a2a.server.routes.agent_card_routes import create_agent_card_routes
from a2a.server.routes.fastapi_routes import add_a2a_routes_to_fastapi
from a2a.server.routes.jsonrpc_routes import create_jsonrpc_routes
from a2a.server.tasks.inmemory_task_store import InMemoryTaskStore
from a2a.server.tasks.task_updater import TaskUpdater
from a2a.types.a2a_pb2 import (
    AgentCapabilities,
    AgentCard,
    AgentInterface,
    AgentSkill,
    Message,
    Part,
    Role,
    SendMessageRequest,
    Task,
    TaskState,
    TaskStatus,
)
from fastapi import FastAPI

from api.agents.contracts import RouterOutput, SourceItem
from api.agents.live_data import LiveDataAgent
from api.agents.retrieval import RetrievalAgent

log = logging.getLogger("sahaya.agents.a2a")


class RetrievalClient(Protocol):
    async def retrieve(self, query: str, route: RouterOutput) -> list[SourceItem]: ...


class LiveDataClient(Protocol):
    async def fetch(
        self, question: str, route: RouterOutput
    ) -> tuple[list[SourceItem], list[str]]: ...


class InProcessRetrievalClient:
    def __init__(self, agent: RetrievalAgent) -> None:
        self._agent = agent

    async def retrieve(self, query: str, route: RouterOutput) -> list[SourceItem]:
        return await self._agent.retrieve(query, route)


class InProcessLiveDataClient:
    def __init__(self, agent: LiveDataAgent) -> None:
        self._agent = agent

    async def fetch(self, question: str, route: RouterOutput) -> tuple[list[SourceItem], list[str]]:
        return await self._agent.fetch(question, route)


def _extract_payload_text(events: list[Any]) -> str:
    """Pull JSON payload text out of A2A StreamResponse events (artifact, task, or message)."""
    for ev in reversed(events):
        if ev.HasField("artifact_update"):
            for part in ev.artifact_update.artifact.parts:
                if part.text:
                    return part.text
        if ev.HasField("task"):
            for artifact in ev.task.artifacts:
                for part in artifact.parts:
                    if part.text:
                        return part.text
            if ev.task.status.HasField("message"):
                for part in ev.task.status.message.parts:
                    if part.text:
                        return part.text
        if ev.HasField("message"):
            for part in ev.message.parts:
                if part.text:
                    return part.text
        if ev.HasField("status_update") and ev.status_update.status.HasField("message"):
            for part in ev.status_update.status.message.parts:
                if part.text:
                    return part.text
    raise RuntimeError("A2A agent returned no text payload")


async def _send_a2a_json(
    base_url: str,
    payload: dict[str, Any],
    *,
    httpx_client: httpx.AsyncClient | None = None,
    timeout_s: float = 15.0,
) -> dict[str, Any]:
    owns_client = httpx_client is None
    client_http = httpx_client or httpx.AsyncClient(timeout=timeout_s)
    try:
        resolver = A2ACardResolver(client_http, base_url.rstrip("/"))
        card = await resolver.get_agent_card()
        factory = ClientFactory(ClientConfig(httpx_client=client_http, streaming=False))
        a2a_client = factory.create(card)
        req = SendMessageRequest(
            message=Message(
                message_id=str(uuid.uuid4()),
                role=Role.ROLE_USER,
                parts=[Part(text=json.dumps(payload, ensure_ascii=False))],
            )
        )
        events = [ev async for ev in a2a_client.send_message(req)]
        raw = _extract_payload_text(events)
        return json.loads(raw)
    finally:
        if owns_client:
            await client_http.aclose()


class A2ARetrievalClient:
    """Talks to a remote (or ASGI-mounted) Retrieval A2A service."""

    def __init__(
        self,
        base_url: str,
        *,
        httpx_client: httpx.AsyncClient | None = None,
        timeout_s: float = 15.0,
    ) -> None:
        self._base_url = base_url
        self._httpx_client = httpx_client
        self._timeout_s = timeout_s

    async def retrieve(self, query: str, route: RouterOutput) -> list[SourceItem]:
        data = await _send_a2a_json(
            self._base_url,
            {"query": query, "route": route.to_dict()},
            httpx_client=self._httpx_client,
            timeout_s=self._timeout_s,
        )
        return [SourceItem.from_dict(item) for item in data.get("sources", [])]


class A2ALiveDataClient:
    """Talks to a remote (or ASGI-mounted) Live-Data A2A service."""

    def __init__(
        self,
        base_url: str,
        *,
        httpx_client: httpx.AsyncClient | None = None,
        timeout_s: float = 15.0,
    ) -> None:
        self._base_url = base_url
        self._httpx_client = httpx_client
        self._timeout_s = timeout_s

    async def fetch(self, question: str, route: RouterOutput) -> tuple[list[SourceItem], list[str]]:
        data = await _send_a2a_json(
            self._base_url,
            {"question": question, "route": route.to_dict()},
            httpx_client=self._httpx_client,
            timeout_s=self._timeout_s,
        )
        sources = [SourceItem.from_dict(item) for item in data.get("sources", [])]
        return sources, list(data.get("tools_used", []))


class RetrievalAgentExecutor(AgentExecutor):
    """A2A server executor wrapping RetrievalAgent."""

    def __init__(self, agent: RetrievalAgent) -> None:
        self._agent = agent

    async def execute(self, context: RequestContext, event_queue: EventQueue) -> None:
        updater = TaskUpdater(event_queue, context.task_id or "", context.context_id or "")
        if context.current_task is None:
            await event_queue.enqueue_event(
                Task(
                    id=updater.task_id,
                    context_id=updater.context_id,
                    status=TaskStatus(state=TaskState.TASK_STATE_WORKING),
                )
            )
        try:
            body = json.loads(context.get_user_input())
            route = RouterOutput.from_dict(body["route"])
            sources = await self._agent.retrieve(body["query"], route)
            payload = json.dumps({"sources": [s.to_dict() for s in sources]}, ensure_ascii=False)
            await updater.add_artifact([Part(text=payload)], name="retrieval_sources")
            await updater.complete()
        except Exception as exc:
            log.exception("Retrieval A2A execution failed")
            await updater.failed(updater.new_agent_message([Part(text=str(exc))]))

    async def cancel(self, context: RequestContext, event_queue: EventQueue) -> None:
        updater = TaskUpdater(event_queue, context.task_id or "", context.context_id or "")
        await updater.update_status(TaskState.TASK_STATE_CANCELED)


class LiveDataAgentExecutor(AgentExecutor):
    """A2A server executor wrapping LiveDataAgent."""

    def __init__(self, agent: LiveDataAgent) -> None:
        self._agent = agent

    async def execute(self, context: RequestContext, event_queue: EventQueue) -> None:
        updater = TaskUpdater(event_queue, context.task_id or "", context.context_id or "")
        if context.current_task is None:
            await event_queue.enqueue_event(
                Task(
                    id=updater.task_id,
                    context_id=updater.context_id,
                    status=TaskStatus(state=TaskState.TASK_STATE_WORKING),
                )
            )
        try:
            body = json.loads(context.get_user_input())
            route = RouterOutput.from_dict(body["route"])
            sources, tools_used = await self._agent.fetch(body["question"], route)
            payload = json.dumps(
                {"sources": [s.to_dict() for s in sources], "tools_used": tools_used},
                ensure_ascii=False,
            )
            await updater.add_artifact([Part(text=payload)], name="live_data_sources")
            await updater.complete()
        except Exception as exc:
            log.exception("LiveData A2A execution failed")
            await updater.failed(updater.new_agent_message([Part(text=str(exc))]))

    async def cancel(self, context: RequestContext, event_queue: EventQueue) -> None:
        updater = TaskUpdater(event_queue, context.task_id or "", context.context_id or "")
        await updater.update_status(TaskState.TASK_STATE_CANCELED)


def retrieval_agent_card(base_url: str = "http://localhost:8002") -> AgentCard:
    return AgentCard(
        name="sahaya-retrieval",
        description="Hybrid pgvector + Neo4j GraphRAG disaster retrieval agent",
        version="0.2.0",
        supported_interfaces=[
            AgentInterface(
                url=base_url.rstrip("/"),
                protocol_binding="JSONRPC",
                protocol_version="1.0",
            )
        ],
        capabilities=AgentCapabilities(streaming=False, push_notifications=False),
        default_input_modes=["application/json", "text/plain"],
        default_output_modes=["application/json"],
        skills=[
            AgentSkill(
                id="hybrid_graph_retrieve",
                name="Hybrid + Graph Retrieval",
                description=(
                    "Retrieves cited NDMA/KSDMA document chunks and Neo4j camp/alert paths."
                ),
                tags=["rag", "graphrag", "disaster"],
            )
        ],
    )


def live_data_agent_card(base_url: str = "http://localhost:8003") -> AgentCard:
    return AgentCard(
        name="sahaya-live-data",
        description="Official live-data MCP tool execution agent (alerts, rivers, camps, cyclone)",
        version="0.2.0",
        supported_interfaces=[
            AgentInterface(
                url=base_url.rstrip("/"),
                protocol_binding="JSONRPC",
                protocol_version="1.0",
            )
        ],
        capabilities=AgentCapabilities(streaming=False, push_notifications=False),
        default_input_modes=["application/json", "text/plain"],
        default_output_modes=["application/json"],
        skills=[
            AgentSkill(
                id="live_mcp_fetch",
                name="Live MCP Data Fetch",
                description="Calls sahaya-live MCP tools with freshness checks.",
                tags=["mcp", "alerts", "live"],
            )
        ],
    )


def build_a2a_app(agent_card: AgentCard, executor: AgentExecutor) -> FastAPI:
    app = FastAPI(title=agent_card.name, version=agent_card.version)
    handler = DefaultRequestHandlerV2(
        agent_executor=executor,
        task_store=InMemoryTaskStore(),
        agent_card=agent_card,
    )
    add_a2a_routes_to_fastapi(
        app,
        agent_card_routes=create_agent_card_routes(agent_card),
        jsonrpc_routes=create_jsonrpc_routes(handler, rpc_url="/"),
    )

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "agent": agent_card.name}

    return app
