"""Live data in Postgres (the Render setup), end to end. Needs TEST_DATABASE_URL."""

import hashlib
from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from psycopg_pool import AsyncConnectionPool

from api.config import get_settings
from api.db import apply_schema, configure_async, connect
from api.main import create_app
from api.telemetry import PgTelemetry
from mcp_servers.common.cache import LiveCache, PostgresLiveCache

ALERTS = {
    "source": {"name": "KSDMA (test)", "url": "https://example.gov.in/alerts"},
    "fetched_at": "2026-07-01T06:00:00+05:30",
    "records": [{"district": "Thrissur", "level": "red", "hazard": "heavy rain"}],
}
HEADERS = {"X-Sahaya-Ingest-Secret": "ing-sec"}


def reset(database_url: str) -> None:
    apply_schema(database_url)
    with connect(database_url) as conn:
        conn.execute("DELETE FROM live_feeds")
        conn.execute("DELETE FROM raw_snapshots WHERE name LIKE 'test_%'")
        conn.commit()


def test_ingest_api_writes_live_feeds_and_raw_snapshots(database_url: str, monkeypatch) -> None:
    reset(database_url)
    monkeypatch.setenv("INGEST_SECRET", "ing-sec")
    get_settings.cache_clear()

    @asynccontextmanager
    async def factory():
        async with AsyncConnectionPool(database_url, configure=configure_async, open=False) as pool:
            yield SimpleNamespace(_db_pool=pool, _embedder=None)

    try:
        with TestClient(create_app(factory)) as client:
            assert client.put("/internal/live/alerts", json=ALERTS).status_code == 403
            assert (
                client.put("/internal/live/other", json=ALERTS, headers=HEADERS).status_code == 422
            )

            put = client.put("/internal/live/alerts", json=ALERTS, headers=HEADERS)
            assert put.status_code == 200 and put.json() == {"name": "alerts", "records": 1}

            digest_url = "/internal/raw/test_alerts/digest"
            assert client.get(digest_url, headers=HEADERS).json() == {"digest": ""}
            body = b'{"raw": true}'
            raw = client.post(
                "/internal/raw/test_alerts",
                params={"fetched_at": "2026-07-01T06:00:00Z", "ext": "json"},
                content=body,
                headers={**HEADERS, "Content-Type": "application/octet-stream"},
            )
            assert raw.status_code == 200, raw.text
            expected = hashlib.sha256(body).hexdigest()
            assert client.get(digest_url, headers=HEADERS).json() == {"digest": expected}
            bad = client.post(
                "/internal/raw/../etc",
                params={"fetched_at": "2026-07-01T06:00:00Z", "ext": "json"},
                content=body,
                headers=HEADERS,
            )
            assert bad.status_code in (404, 422)
    finally:
        get_settings.cache_clear()

    # The MCP tools read the same row.
    feed = PostgresLiveCache(database_url).load("alerts")
    assert feed.source_url == "https://example.gov.in/alerts"
    assert feed.records[0]["level"] == "red"


def test_mcp_cache_picks_postgres_from_env(database_url: str, monkeypatch) -> None:
    monkeypatch.setenv("LIVE_DATA_BACKEND", "postgres")
    monkeypatch.setenv("DATABASE_URL", database_url)
    assert isinstance(LiveCache.from_env(), PostgresLiveCache)


@pytest.mark.anyio
async def test_dashboard_reads_live_feeds_from_postgres(database_url: str) -> None:
    reset(database_url)
    with connect(database_url) as conn:
        conn.execute(
            "INSERT INTO live_feeds (name, payload, fetched_at) VALUES ('alerts', %s, %s)",
            (__import__("json").dumps(ALERTS), ALERTS["fetched_at"]),
        )
        conn.commit()
    async with AsyncConnectionPool(database_url, configure=configure_async, open=False) as pool:
        telemetry = PgTelemetry(pool, live_backend="postgres")
        rows = await telemetry.current_alerts()
    assert [r.district for r in rows] == ["Thrissur"]
