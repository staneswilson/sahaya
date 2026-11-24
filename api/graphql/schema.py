"""Strawberry GraphQL schema for Sahaya's volunteer dashboard."""

import strawberry
from strawberry.fastapi import GraphQLRouter
from strawberry.types import Info

from api.telemetry import DashboardStore, InMemoryTelemetry


@strawberry.type
class DistrictAlert:
    district: str
    level: str
    hazard: str | None
    valid_for: str | None
    issued_at: str | None
    source_url: str
    fetched_at: str | None
    stale: bool


@strawberry.type
class QuestionStat:
    question: str
    lang: str
    count: int


@strawberry.type
class FeedStatus:
    alerts_available: bool
    alerts_fetched_at: str | None
    alerts_stale: bool
    river_levels_available: bool
    river_levels_fetched_at: str | None
    river_levels_stale: bool
    relief_camps_available: bool
    relief_camps_fetched_at: str | None
    relief_camps_stale: bool
    total_queries: int
    total_refusals: int


def _get_store(info: Info) -> DashboardStore:
    req = info.context["request"]
    store = getattr(req.app.state, "dashboard_store", None)
    if store is None:
        return InMemoryTelemetry()
    return store


@strawberry.type
class Query:
    @strawberry.field
    async def alerts_by_district(
        self, info: Info, district: str | None = None
    ) -> list[DistrictAlert]:
        rows = await _get_store(info).current_alerts(district=district)
        return [
            DistrictAlert(
                district=r.district,
                level=r.level,
                hazard=r.hazard,
                valid_for=r.valid_for,
                issued_at=r.issued_at,
                source_url=r.source_url,
                fetched_at=r.fetched_at,
                stale=r.stale,
            )
            for r in rows
        ]

    @strawberry.field
    async def top_questions(self, info: Info, limit: int = 10, days: int = 7) -> list[QuestionStat]:
        bounded = max(1, min(limit, 50))
        rows = await _get_store(info).top_questions(limit=bounded, days=max(1, days))
        return [QuestionStat(question=r.question, lang=r.lang, count=r.count) for r in rows]

    @strawberry.field
    async def refused_questions(
        self, info: Info, limit: int = 20, days: int = 7
    ) -> list[QuestionStat]:
        bounded = max(1, min(limit, 50))
        rows = await _get_store(info).refused_questions(limit=bounded, days=max(1, days))
        return [QuestionStat(question=r.question, lang=r.lang, count=r.count) for r in rows]

    @strawberry.field
    async def feed_status(self, info: Info) -> FeedStatus:
        s = await _get_store(info).feed_health()
        return FeedStatus(
            alerts_available=s.alerts_available,
            alerts_fetched_at=s.alerts_fetched_at,
            alerts_stale=s.alerts_stale,
            river_levels_available=s.river_levels_available,
            river_levels_fetched_at=s.river_levels_fetched_at,
            river_levels_stale=s.river_levels_stale,
            relief_camps_available=s.relief_camps_available,
            relief_camps_fetched_at=s.relief_camps_fetched_at,
            relief_camps_stale=s.relief_camps_stale,
            total_queries=s.total_queries,
            total_refusals=s.total_refusals,
        )


schema = strawberry.Schema(query=Query)


def create_graphql_router() -> GraphQLRouter:
    return GraphQLRouter(schema)
