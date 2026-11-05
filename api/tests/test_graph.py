from datetime import UTC, datetime, timedelta

import pytest

from api.rag.graph import Neo4jGraphRetriever, NoGraph


class _FakeResult:
    def __init__(self, rows: list[dict]) -> None:
        self._rows = rows

    def __aiter__(self):
        self._iter = iter(self._rows)
        return self

    async def __anext__(self):
        try:
            return next(self._iter)
        except StopIteration as exc:
            raise StopAsyncIteration from exc


class _FakeSession:
    def __init__(self, rows: list[dict]) -> None:
        self._rows = rows
        self.queries: list[tuple[str, dict]] = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def run(self, cypher: str, params: dict):
        self.queries.append((cypher, params))
        return _FakeResult(self._rows)


class _FakeDriver:
    def __init__(self, rows: list[dict]) -> None:
        self.session_obj = _FakeSession(rows)

    def session(self, database: str = "neo4j"):
        return self.session_obj

    async def close(self):
        return None


@pytest.mark.anyio
async def test_neo4j_graph_retriever_uses_parameterized_cypher_and_flags_stale() -> None:
    stale_ts = (datetime.now(UTC) - timedelta(hours=8)).isoformat()
    driver = _FakeDriver(
        [
            {
                "district": "Thrissur",
                "taluk": "Chalakudy",
                "camp_name": "School Hall",
                "address": "NH544",
                "status": "open",
                "alert_level": "red",
                "hazard": "heavy rainfall",
                "source_url": "https://sdma.kerala.gov.in/camps",
                "fetched_at": stale_ts,
            }
        ]
    )
    graph = Neo4jGraphRetriever("bolt://localhost:7687", "neo4j", "pw", driver=driver)
    items = await graph.query(district="Thrissur", taluk="Chalakudy", intent="multi_hop")

    assert len(items) == 1
    assert items[0].kind == "graph"
    assert items[0].stale is True
    assert items[0].url == "https://sdma.kerala.gov.in/camps"
    assert "$district" in driver.session_obj.queries[0][0]
    assert driver.session_obj.queries[0][1]["district"] == "Thrissur"


@pytest.mark.anyio
async def test_no_graph_returns_empty() -> None:
    assert await NoGraph().query(district="Thrissur") == []
