"""Runtime settings, read from environment variables (and .env when present)."""

from functools import lru_cache
from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql://sahaya:sahaya-local-only@localhost:5432/sahaya"

    # LLM: one interface, provider picked here (see api/llm)
    llm_provider: Literal["gemini", "groq"] = "gemini"
    gemini_api_key: SecretStr | None = None
    gemini_model: str = "gemini-2.5-flash"
    groq_api_key: SecretStr | None = None
    groq_model: str = "llama-3.3-70b-versatile"
    llm_timeout_s: float = 30.0

    # Embeddings: BGE-M3 locally (sentence-transformers) or via the HF Inference API.
    # "hash" is a non-semantic offline embedder for tests and smoke runs only.
    embedding_provider: Literal["local", "hf_api", "hash"] = "local"
    embedding_model: str = "BAAI/bge-m3"
    hf_token: SecretStr | None = None

    # sahaya-live MCP server (Streamable HTTP), e.g. http://localhost:8001/mcp.
    # Leave empty to answer from documents only.
    mcp_server_url: str | None = None

    # Phase 2 multi-agent & A2A settings
    agent_transport: Literal["inprocess", "a2a"] = "inprocess"
    retrieval_a2a_url: str | None = None
    live_data_a2a_url: str | None = None
    use_llm_router: bool = False

    # Phase 2 Neo4j AuraDB / local Neo4j
    neo4j_uri: str | None = None
    neo4j_user: str = "neo4j"
    neo4j_password: SecretStr | None = None

    # Phase 2 opt-in memory & internal service auth
    memory_enabled: bool = True
    memory_secret: SecretStr | None = None
    bot_secret: SecretStr | None = None
    ingest_secret: SecretStr | None = None

    # Live data cache location (shared with dashboard GraphQL alerts view)
    live_data_dir: str = "data/live"
    live_data_s3_uri: str | None = None
    # Where live caches live: files (data/live), s3 (LIVE_DATA_S3_URI) or postgres
    # (live_feeds table; the Render deployment). Defaults to s3 when a URI is set.
    live_data_backend: Literal["files", "s3", "postgres"] | None = None

    # How Malayalam answers are produced: "direct" asks the LLM to write Malayalam;
    # "translate" generates English and translates it with IndicTrans2.
    answer_strategy: Literal["direct", "translate"] = "direct"

    # Browsers allowed to call the API (the Next.js app)
    cors_origins: list[str] = ["http://localhost:3000"]

    # Retrieval
    retrieval_candidates: int = 20
    retrieval_top_k: int = 6
    rrf_k: int = 60


@lru_cache
def get_settings() -> Settings:
    return Settings()
