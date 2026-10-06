import math

import httpx
import pytest

from api.rag.embeddings import DIM, HashEmbedder, HFInferenceBGEM3


def cosine(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b, strict=True))


def test_hash_embedder_is_normalised_and_deterministic() -> None:
    emb = HashEmbedder()
    (a,) = emb.embed(["Move to higher ground"])
    (b,) = emb.embed(["Move to higher ground"])
    assert len(a) == DIM
    assert math.isclose(sum(v * v for v in a), 1.0, rel_tol=1e-9)
    assert a == b


def test_hash_embedder_ranks_overlapping_text_higher() -> None:
    emb = HashEmbedder()
    q, near, far = emb.embed(["flood water rising", "flood water level", "cyclone shelter"])
    assert cosine(q, near) > cosine(q, far)


def test_hf_inference_embedder_normalises(monkeypatch: pytest.MonkeyPatch) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == "Bearer secret"
        return httpx.Response(200, json=[[3.0, 4.0] + [0.0] * (DIM - 2)])

    emb = HFInferenceBGEM3("secret")
    emb._client = httpx.Client(transport=httpx.MockTransport(handler), headers=emb._client.headers)
    (vec,) = emb.embed(["hello"])
    assert vec[:2] == pytest.approx([0.6, 0.8])
