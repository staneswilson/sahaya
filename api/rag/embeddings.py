"""Text embeddings. BGE-M3 gives one 1024-dim space for Malayalam and English,
so a Malayalam question can retrieve an English chunk and vice versa."""

import hashlib
import math
import re
from typing import Protocol

import httpx

from api.config import Settings

DIM = 1024


class Embedder(Protocol):
    dim: int

    def embed(self, texts: list[str]) -> list[list[float]]: ...


def _normalise(vec: list[float]) -> list[float]:
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [v / norm for v in vec]


class LocalBGEM3:
    """BGE-M3 dense vectors via sentence-transformers (pip extra: local-embeddings)."""

    dim = DIM

    def __init__(self, model_name: str = "BAAI/bge-m3") -> None:
        from sentence_transformers import SentenceTransformer  # heavy import, keep lazy

        self._model = SentenceTransformer(model_name)

    def embed(self, texts: list[str]) -> list[list[float]]:
        vectors = self._model.encode(
            texts, batch_size=16, normalize_embeddings=True, show_progress_bar=False
        )
        return [v.tolist() for v in vectors]


class HFInferenceBGEM3:
    """BGE-M3 through the Hugging Face Inference API, so the API image stays small."""

    dim = DIM

    def __init__(self, token: str, model_name: str = "BAAI/bge-m3", timeout: float = 30.0):
        self._url = (
            f"https://router.huggingface.co/hf-inference/models/{model_name}"
            "/pipeline/feature-extraction"
        )
        self._client = httpx.Client(headers={"Authorization": f"Bearer {token}"}, timeout=timeout)

    def embed(self, texts: list[str]) -> list[list[float]]:
        response = self._client.post(self._url, json={"inputs": texts})
        response.raise_for_status()
        vectors = response.json()
        if len(vectors) != len(texts) or len(vectors[0]) != self.dim:
            raise ValueError("unexpected embedding shape from the inference API")
        return [_normalise(v) for v in vectors]


class HashEmbedder:
    """Deterministic bag-of-character-trigrams vectors.

    Not semantic and not cross-lingual: use it only for tests and for checking
    the pipeline end to end without downloading a model.
    """

    dim = DIM

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [self._embed_one(t) for t in texts]

    def _embed_one(self, text: str) -> list[float]:
        vec = [0.0] * self.dim
        for word in re.findall(r"[\wഀ-ൿ]+", text.lower()):
            padded = f" {word} "
            for i in range(len(padded) - 2):
                digest = hashlib.blake2b(padded[i : i + 3].encode(), digest_size=4).digest()
                vec[int.from_bytes(digest, "little") % self.dim] += 1.0
        return _normalise(vec)


def get_embedder(settings: Settings) -> Embedder:
    if settings.embedding_provider == "local":
        return LocalBGEM3(settings.embedding_model)
    if settings.embedding_provider == "hf_api":
        if settings.hf_token is None:
            raise RuntimeError("EMBEDDING_PROVIDER=hf_api needs HF_TOKEN")
        return HFInferenceBGEM3(settings.hf_token.get_secret_value(), settings.embedding_model)
    return HashEmbedder()
