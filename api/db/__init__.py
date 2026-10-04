"""Postgres helpers shared by ingestion and the API."""

from pathlib import Path

import psycopg
from pgvector.psycopg import register_vector, register_vector_async

SCHEMA_PATH = Path(__file__).with_name("schema.sql")


def connect(database_url: str) -> psycopg.Connection:
    conn = psycopg.connect(database_url, autocommit=False)
    register_vector(conn)
    return conn


async def configure_async(conn: psycopg.AsyncConnection) -> None:
    """Pool `configure` hook: teach each new connection about the vector type."""
    await register_vector_async(conn)


def apply_schema(database_url: str) -> None:
    # The extension must exist before register_vector can look up the type.
    with psycopg.connect(database_url, autocommit=True) as conn:
        conn.execute(SCHEMA_PATH.read_text(encoding="utf-8"))
