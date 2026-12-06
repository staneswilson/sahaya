"""/internal/ingest/document against real Postgres + pgvector (needs TEST_DATABASE_URL)."""

from contextlib import asynccontextmanager
from types import SimpleNamespace

from fastapi.testclient import TestClient
from psycopg_pool import AsyncConnectionPool

from api.config import get_settings
from api.db import apply_schema, configure_async, connect
from api.main import create_app
from api.rag.embeddings import HashEmbedder

DOC = {
    "doc_id": "ksdma-test-page",
    "title": "Test page",
    "publisher": "KSDMA",
    "lang": "en",
    "source_url": "https://example.gov.in/test-page",
    "text": "Move to higher ground before flood water enters. Switch off the mains.",
    "section": "During a flood",
    "hazards": ["flood"],
}


def active_rows(database_url: str) -> list[tuple]:
    with connect(database_url) as conn:
        return conn.execute(
            "SELECT section, content_sha256 FROM chunks "
            "WHERE doc_id = %s AND superseded_at IS NULL",
            (DOC["doc_id"],),
        ).fetchall()


def test_ingest_document_stores_skips_unchanged_and_supersedes(
    database_url: str, monkeypatch
) -> None:
    apply_schema(database_url)
    with connect(database_url) as conn:
        conn.execute("DELETE FROM chunks WHERE doc_id = %s", (DOC["doc_id"],))
        conn.commit()
    monkeypatch.setenv("INGEST_SECRET", "ing-sec")
    get_settings.cache_clear()

    @asynccontextmanager
    async def factory():
        async with AsyncConnectionPool(database_url, configure=configure_async, open=False) as pool:
            yield SimpleNamespace(_db_pool=pool, _embedder=HashEmbedder())

    headers = {"X-Sahaya-Ingest-Secret": "ing-sec"}
    try:
        with TestClient(create_app(factory)) as client:
            assert client.post("/internal/ingest/document", json=DOC).status_code == 403

            first = client.post("/internal/ingest/document", json=DOC, headers=headers)
            assert first.status_code == 200, first.text
            assert first.json()["chunks"] >= 1
            rows = active_rows(database_url)
            assert rows and rows[0][0] == "During a flood" and rows[0][1]

            # The hourly re-fetch of identical text must not add or re-embed chunks.
            again = client.post("/internal/ingest/document", json=DOC, headers=headers)
            assert again.json() == {"doc_id": DOC["doc_id"], "chunks": 0, "unchanged": True}
            assert len(active_rows(database_url)) == len(rows)

            # Changed text replaces the live chunks; the old ones are kept as superseded.
            changed = {**DOC, "text": DOC["text"] + " Boil drinking water."}
            assert client.post("/internal/ingest/document", json=changed, headers=headers).json()[
                "superseded_previous"
            ]
            with connect(database_url) as conn:
                superseded = conn.execute(
                    "SELECT count(*) FROM chunks WHERE doc_id = %s AND superseded_at IS NOT NULL",
                    (DOC["doc_id"],),
                ).fetchone()[0]
            assert superseded == len(rows)
    finally:
        get_settings.cache_clear()
