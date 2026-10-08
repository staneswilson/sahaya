"""Hybrid search against a real Postgres + pgvector (skipped without TEST_DATABASE_URL)."""

import pytest
from psycopg_pool import AsyncConnectionPool

from api.db import apply_schema, configure_async, connect
from api.rag.embeddings import HashEmbedder
from api.rag.ingest import ChunkRecord, store_records
from api.rag.search import PgHybridRetriever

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
        # Re-ingesting replaces rather than duplicates.
        store_records(conn, [record("flood", TEXTS["flood"])], embedder.embed([TEXTS["flood"]]))
        conn.commit()
        assert conn.execute("SELECT count(*) FROM chunks").fetchone()[0] == len(TEXTS)

    async with AsyncConnectionPool(database_url, configure=configure_async, open=False) as pool:
        retriever = PgHybridRetriever(pool, embedder, top_k=2)
        results = await retriever.search("What should I do when flood water enters?")
        assert results[0].doc_id == "flood"
        assert results[0].ranks.keys() == {"vector", "fulltext"}
        assert results[0].source_url == "https://example.gov.in/flood"

        ml = await retriever.search("വെള്ളം കയറിയാൽ എന്ത് ചെയ്യണം")
        assert ml[0].doc_id == "malayalam"
