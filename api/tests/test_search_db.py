"""Postgres + pgvector integration tests (skipped without TEST_DATABASE_URL)."""

import pytest
from psycopg_pool import AsyncConnectionPool

from api.db import apply_schema, configure_async, connect
from api.memory import PgMemoryStore
from api.rag.embeddings import HashEmbedder
from api.rag.ingest import ChunkRecord, store_records
from api.rag.search import PgHybridRetriever
from api.telemetry import PgTelemetry

TEXTS = {
    "flood": "Move to higher ground and switch off electricity before flood water enters.",
    "cyclone": "During a cyclone stay indoors away from windows and keep a radio on.",
    "landslide": "Watch for cracks on slopes and leave the area if you hear rumbling.",
    "malayalam": "വെള്ളം കയറിയാൽ ഉയർന്ന സ്ഥലത്തേക്ക് മാറുക.",
}


def record(doc_id: str, text: str) -> ChunkRecord:
    return ChunkRecord(
        doc_id=doc_id,
        chunk_index=0,
        text=text,
        lang="ml" if doc_id == "malayalam" else "en",
        source_url=f"https://example.gov.in/{doc_id}",
        title=doc_id.title(),
        section=None,
        publisher="NDMA",
        published_date=None,
        retrieved_at=None,
        hazards=[],
    )


@pytest.mark.anyio
async def test_hybrid_search_finds_the_matching_chunk(database_url: str) -> None:
    apply_schema(database_url)
    embedder = HashEmbedder()
    with connect(database_url) as conn:
        conn.execute("TRUNCATE chunks")
        for doc_id, text in TEXTS.items():
            store_records(conn, [record(doc_id, text)], embedder.embed([text]))
        # Re-ingesting replaces rather than duplicates when supersede=False.
        store_records(conn, [record("flood", TEXTS["flood"])], embedder.embed([TEXTS["flood"]]))
        # Supersede mode preserves historical rows while marking them superseded_at.
        updated_flood = "Move immediately to upper floors and unplug appliances."
        store_records(
            conn,
            [record("flood", updated_flood)],
            embedder.embed([updated_flood]),
            supersede=True,
        )
        conn.commit()
        assert conn.execute("SELECT count(*) FROM chunks").fetchone()[0] == len(TEXTS) + 1
        assert conn.execute("SELECT count(*) FROM chunks WHERE superseded_at IS NULL").fetchone()[
            0
        ] == len(TEXTS)

    async with AsyncConnectionPool(database_url, configure=configure_async, open=False) as pool:
        retriever = PgHybridRetriever(pool, embedder, top_k=2)
        results = await retriever.search("Move to upper floors and unplug appliances")
        assert results[0].doc_id == "flood"
        assert "upper floors" in results[0].text
        assert results[0].ranks.keys() == {"vector", "fulltext"}
        assert results[0].source_url == "https://example.gov.in/flood"

        ml = await retriever.search("വെള്ളം കയറിയാൽ എന്ത് ചെയ്യണം")
        assert ml[0].doc_id == "malayalam"


@pytest.mark.anyio
async def test_pg_memory_and_telemetry_round_trip(database_url: str) -> None:
    apply_schema(database_url)
    embedder = HashEmbedder()
    with connect(database_url) as conn:
        conn.execute("TRUNCATE user_memory, user_consent, query_logs")
        conn.commit()

    async with AsyncConnectionPool(database_url, configure=configure_async, open=False) as pool:
        mem = PgMemoryStore(pool, embedder)
        assert (await mem.recall("pg-u1", "flood?")).should_ask_consent is True
        await mem.set_consent("pg-u1", True)
        await mem.maybe_capture_from_turn(
            "pg-u1",
            question="We have an elderly parent in Thrissur",
            district="Thrissur",
            lang="ml",
        )
        recalled = await mem.recall("pg-u1", "elderly evacuation")
        assert recalled.consented and recalled.district == "Thrissur" and recalled.lang == "ml"
        assert (await mem.recall("pg-u2", "elderly")).district is None
        assert await mem.forget("pg-u1") >= 1

        tel = PgTelemetry(pool)
        await tel.log(
            question="Call me at 9876543210 about floods",
            lang="en",
            intent="guidance",
            district="Thrissur",
            refused=False,
            tools_used=[],
            latency_ms=42,
        )
        await tel.log(
            question="Who won cricket?",
            lang="en",
            intent="out_of_scope",
            district=None,
            refused=True,
            tools_used=[],
            latency_ms=10,
        )
        top = await tel.top_questions()
        refused = await tel.refused_questions()
        assert len(top) == 2
        assert all("9876543210" not in q.question for q in top)
        assert refused[0].question == "Who won cricket?"
