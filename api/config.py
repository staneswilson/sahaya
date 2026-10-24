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
