"""Shared data contracts across Sahaya's five-agent pipeline and A2A boundary."""

from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from typing import Any, Literal

from api.lang import Lang

Intent = Literal["guidance", "live_status", "location", "multi_hop", "out_of_scope"]
SourceKind = Literal["document", "live", "graph"]


@dataclass
class RouterOutput:
    intent: Intent
    lang: Lang
    district: str | None = None
    taluk: str | None = None
    station: str | None = None
    hazards: list[str] = field(default_factory=list)
    needs_rag: bool = True
    needs_live: bool = False
    needs_graph: bool = False
    memory_summary: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "RouterOutput":
        return cls(
            intent=data["intent"],
            lang=data["lang"],
            district=data.get("district"),
            taluk=data.get("taluk"),
            station=data.get("station"),
            hazards=list(data.get("hazards") or []),
            needs_rag=bool(data.get("needs_rag", True)),
            needs_live=bool(data.get("needs_live", False)),
            needs_graph=bool(data.get("needs_graph", False)),
            memory_summary=data.get("memory_summary"),
        )


@dataclass
class SourceItem:
    """Unified evidence item passed between Retrieval/LiveData, Responder, and Verifier."""

    kind: SourceKind
    title: str
    url: str
    content: str
    section: str | None = None
    publisher: str | None = None
    published_date: str | None = None
    retrieved_at: str | None = None
    stale: bool = False
    experimental: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "SourceItem":
        pub = data.get("published_date")
        ret = data.get("retrieved_at")
        return cls(
            kind=data["kind"],
            title=data["title"],
            url=data.get("url") or "",
            content=data["content"],
            section=data.get("section"),
            publisher=data.get("publisher"),
            published_date=pub.isoformat() if isinstance(pub, (date, datetime)) else pub,
            retrieved_at=ret.isoformat() if isinstance(ret, (date, datetime)) else ret,
            stale=bool(data.get("stale", False)),
            experimental=bool(data.get("experimental", False)),
        )


@dataclass
class AgentStep:
    """Structured execution trace entry for one pipeline stage."""

    agent: str
    input_summary: dict[str, Any]
    output_summary: dict[str, Any]
    duration_ms: int
    status: Literal["ok", "fallback", "skipped", "error"] = "ok"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
