"""Neo4j GraphRAG client for Kerala administrative & disaster knowledge graph.

Graph model (Phase 2, Week 7):
    (District)-[:HAS_TALUK]->(Taluk)-[:HAS_VILLAGE]->(Village)
    (Alert)-[:COVERS]->(District)
    (Camp)-[:IN]->(Taluk)
    (RiverStation)-[:NEAR]->(Taluk)
    (Document)-[:ABOUT]->(HazardType)

All queries use parameterized Cypher templates (never LLM-generated Cypher)
and return SourceItem(kind="graph", ...) carrying source_url and fetched_at.
"""

import json
import logging
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

from api.agents.contracts import Intent, SourceItem

log = logging.getLogger("sahaya.rag.graph")
STALE_AFTER = timedelta(hours=6)

_CAMPS_IN_ALERTED_TALUKS_CYPHER = """
MATCH (a:Alert)-[:COVERS]->(d:District)-[:HAS_TALUK]->(t:Taluk)<-[:IN]-(c:Camp)
WHERE a.superseded_at IS NULL AND c.superseded_at IS NULL
  AND ($district IS NULL OR d.name = $district)
  AND ($taluk IS NULL OR toLower(t.name) = toLower($taluk))
  AND (c.status IS NULL OR toLower(c.status) = 'open')
RETURN d.name AS district,
       t.name AS taluk,
       c.name AS camp_name,
       c.address AS address,
       c.status AS status,
       a.level AS alert_level,
       a.hazard AS hazard,
       coalesce(c.source_url, a.source_url) AS source_url,
       coalesce(c.fetched_at, a.fetched_at) AS fetched_at
ORDER BY
  CASE a.level WHEN 'red' THEN 1 WHEN 'orange' THEN 2 WHEN 'yellow' THEN 3 ELSE 4 END,
  t.name, c.name
LIMIT $limit
"""

_CAMPS_BY_LOCATION_CYPHER = """
MATCH (d:District)-[:HAS_TALUK]->(t:Taluk)<-[:IN]-(c:Camp)
WHERE c.superseded_at IS NULL
  AND ($district IS NULL OR d.name = $district)
  AND ($taluk IS NULL OR toLower(t.name) = toLower($taluk))
RETURN d.name AS district,
       t.name AS taluk,
       c.name AS camp_name,
       c.address AS address,
       c.status AS status,
       c.source_url AS source_url,
       c.fetched_at AS fetched_at
ORDER BY t.name, c.name
LIMIT $limit
"""

_RIVERS_BY_LOCATION_CYPHER = """
MATCH (d:District)-[:HAS_TALUK]->(t:Taluk)<-[:NEAR]-(r:RiverStation)
WHERE r.superseded_at IS NULL
  AND ($district IS NULL OR d.name = $district)
  AND ($taluk IS NULL OR toLower(t.name) = toLower($taluk))
RETURN d.name AS district,
       t.name AS taluk,
       r.name AS station,
       r.river AS river,
       r.level_m AS level_m,
       r.warning_level_m AS warning_level_m,
       r.danger_level_m AS danger_level_m,
       r.source_url AS source_url,
       r.fetched_at AS fetched_at
ORDER BY r.name
LIMIT $limit
"""

_DOCS_ABOUT_HAZARD_CYPHER = """
MATCH (doc:Document)-[:ABOUT]->(h:HazardType)
WHERE toLower(h.name) IN $hazards
RETURN doc.title AS title,
       doc.lang AS lang,
       doc.publisher AS publisher,
       doc.source_url AS source_url,
       h.name AS hazard
LIMIT $limit
"""


class GraphRetriever(Protocol):
    async def query(
        self,
        *,
        district: str | None = None,
        taluk: str | None = None,
        hazards: list[str] | None = None,
        intent: Intent = "location",
    ) -> list[SourceItem]: ...


class NoGraph:
    """Fallback when Neo4j is not configured."""

    async def query(
        self,
        *,
        district: str | None = None,
        taluk: str | None = None,
        hazards: list[str] | None = None,
        intent: Intent = "location",
    ) -> list[SourceItem]:
        return []


def _parse_fetched_at(raw: Any) -> tuple[str | None, bool]:
    if raw is None:
        return None, False
    if hasattr(raw, "to_native"):
        raw = raw.to_native()
    if isinstance(raw, datetime):
        dt = raw if raw.tzinfo else raw.replace(tzinfo=UTC)
        return dt.isoformat(), (datetime.now(UTC) - dt) > STALE_AFTER
    if isinstance(raw, str):
        try:
            dt = datetime.fromisoformat(raw)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=UTC)
            return dt.isoformat(), (datetime.now(UTC) - dt) > STALE_AFTER
        except ValueError:
            return raw, False
    return str(raw), False


def records_to_source_items(rows: list[dict[str, Any]], *, query_label: str) -> list[SourceItem]:
    items: list[SourceItem] = []
    for row in rows:
        fetched_at, stale = _parse_fetched_at(row.get("fetched_at"))
        url = str(row.get("source_url") or "")
        if not url:
            continue
        payload = {k: v for k, v in row.items() if v is not None}
        payload["stale"] = stale
        title_parts = [query_label]
        if row.get("district"):
            title_parts.append(str(row["district"]))
        if row.get("taluk"):
            title_parts.append(str(row["taluk"]))
        items.append(
            SourceItem(
                kind="graph",
                title=" · ".join(title_parts),
                url=url,
                content=json.dumps(payload, default=str, ensure_ascii=False),
                publisher=row.get("publisher") or "Sahaya Knowledge Graph",
                retrieved_at=fetched_at,
                stale=stale,
            )
        )
    return items


class Neo4jGraphRetriever:
    """Queries Neo4j AuraDB (or local Neo4j) using safe, parameterized Cypher templates."""

    def __init__(
        self,
        uri: str,
        user: str,
        password: str,
        *,
        database: str = "neo4j",
        limit: int = 10,
        driver: Any = None,
    ) -> None:
        if driver is None:
            from neo4j import AsyncGraphDatabase

            driver = AsyncGraphDatabase.driver(
                uri,
                auth=(user, password),
                connection_timeout=3.0,
                max_connection_pool_size=5,
            )
        self._driver = driver
        self._database = database
        self._limit = limit

    async def close(self) -> None:
        await self._driver.close()

    async def _run_cypher(self, cypher: str, params: dict[str, Any]) -> list[dict[str, Any]]:
        async with self._driver.session(database=self._database) as session:
            result = await session.run(cypher, params)
            return [dict(record) async for record in result]

    async def query(
        self,
        *,
        district: str | None = None,
        taluk: str | None = None,
        hazards: list[str] | None = None,
        intent: Intent = "location",
    ) -> list[SourceItem]:
        items: list[SourceItem] = []
        params = {"district": district, "taluk": taluk, "limit": self._limit}

        if intent == "multi_hop":
            rows = await self._run_cypher(_CAMPS_IN_ALERTED_TALUKS_CYPHER, params)
            items.extend(records_to_source_items(rows, query_label="Graph: alert-covered camps"))

        if not items and (district or taluk):
            rows = await self._run_cypher(_CAMPS_BY_LOCATION_CYPHER, params)
            items.extend(records_to_source_items(rows, query_label="Graph: relief camps"))

            river_rows = await self._run_cypher(_RIVERS_BY_LOCATION_CYPHER, params)
            items.extend(records_to_source_items(river_rows, query_label="Graph: river stations"))

        if hazards and not items:
            norm_hazards = [h.lower() for h in hazards]
            doc_rows = await self._run_cypher(
                _DOCS_ABOUT_HAZARD_CYPHER, {"hazards": norm_hazards, "limit": self._limit}
            )
            items.extend(records_to_source_items(doc_rows, query_label="Graph: hazard documents"))

        return items
