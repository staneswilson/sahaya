"""Extract, chunk, embed and store every downloaded manifest document.

Usage: python -m api.rag.ingest [--manifest data/manifest.toml] [--raw-dir data/raw] [--only ID]

Re-running is safe: a document's old chunks are replaced in the same
transaction that inserts the new ones.
"""

import argparse
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

import psycopg

from api.config import get_settings
from api.db import apply_schema, connect
from api.rag.chunking import TokenCounter, chunk_sections, default_token_counter
from api.rag.download import read_meta
from api.rag.embeddings import Embedder, get_embedder
from api.rag.extract import extract
from api.rag.manifest import SourceDocument, load_manifest

EMBED_BATCH = 32


@dataclass
class ChunkRecord:
    doc_id: str
    chunk_index: int
    text: str
    lang: str
    source_url: str
    title: str
    section: str | None
    publisher: str
    published_date: date | None
    retrieved_at: datetime | None
    hazards: list[str]


def build_records(
    doc: SourceDocument, path: Path, meta: dict, count_tokens: TokenCounter
) -> list[ChunkRecord]:
    source_url = meta.get("source_url") or doc.url
    if not source_url:
        raise ValueError(f"{doc.id}: no source URL in manifest or meta.json; cannot cite it")
    retrieved_at = meta.get("retrieved_at")
    chunks = chunk_sections(extract(path), count_tokens=count_tokens)
    return [
        ChunkRecord(
            doc_id=doc.id,
            chunk_index=c.index,
            text=c.text,
            lang=doc.lang,
            source_url=source_url,
            title=doc.title,
            section=c.section,
            publisher=doc.publisher,
            published_date=doc.published_date,
            retrieved_at=datetime.fromisoformat(retrieved_at) if retrieved_at else None,
            hazards=list(doc.hazards),
        )
        for c in chunks
    ]


def store_records(
    conn: psycopg.Connection,
    records: list[ChunkRecord],
    embeddings: list[list[float]],
    *,
    supersede: bool = False,
) -> None:
    if not records:
        return
    import numpy as np

    with conn.transaction():
        if supersede:
            conn.execute(
                "UPDATE chunks SET superseded_at = now() "
                "WHERE doc_id = %s AND superseded_at IS NULL",
                (records[0].doc_id,),
            )
        else:
            conn.execute("DELETE FROM chunks WHERE doc_id = %s", (records[0].doc_id,))
        with conn.cursor() as cur:
            cur.executemany(
                """
                INSERT INTO chunks (doc_id, chunk_index, text, embedding, lang, source_url,
                                    title, section, publisher, published_date, retrieved_at,
                                    hazards)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                [
                    (
                        r.doc_id,
                        r.chunk_index,
                        r.text,
                        np.asarray(e, dtype=np.float32),
                        r.lang,
                        r.source_url,
                        r.title,
                        r.section,
                        r.publisher,
                        r.published_date,
                        r.retrieved_at,
                        r.hazards,
                    )
                    for r, e in zip(records, embeddings, strict=True)
                ],
            )


def embed_all(embedder: Embedder, texts: list[str]) -> list[list[float]]:
    vectors: list[list[float]] = []
    for i in range(0, len(texts), EMBED_BATCH):
        vectors.extend(embedder.embed(texts[i : i + EMBED_BATCH]))
    return vectors


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--manifest", type=Path, default=Path("data/manifest.toml"))
    parser.add_argument("--raw-dir", type=Path, default=Path("data/raw"))
    parser.add_argument("--only", help="ingest a single document id")
    args = parser.parse_args()

    settings = get_settings()
    apply_schema(settings.database_url)
    embedder = get_embedder(settings)
    count_tokens = default_token_counter()

    docs = [d for d in load_manifest(args.manifest) if not args.only or d.id == args.only]
    with connect(settings.database_url) as conn:
        for doc in docs:
            path = doc.raw_path(args.raw_dir)
            if path is None:
                print(f"skip  {doc.id} (not downloaded)")
                continue
            records = build_records(doc, path, read_meta(args.raw_dir, doc.id), count_tokens)
            if not records:
                print(f"WARN  {doc.id}: no text extracted from {path.name}")
                continue
            store_records(conn, records, embed_all(embedder, [r.text for r in records]))
            print(f"ok    {doc.id}: {len(records)} chunks")


if __name__ == "__main__":
    main()
