from contextlib import asynccontextmanager

from fastapi.testclient import TestClient

from api.agents.answer import AnswerService
from api.main import create_app
from api.tests.fakes import FakeLLM, FakeRetriever, chunk


def make_client(llm: FakeLLM, chunks=None) -> TestClient:
    @asynccontextmanager
    async def factory():
        yield AnswerService(FakeRetriever(chunks or [chunk(1, "Move up.")]), llm)

    return TestClient(create_app(factory))


def test_health() -> None:
    with make_client(FakeLLM()) as client:
        response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_ask_returns_answer_with_citations() -> None:
    with make_client(FakeLLM("Move to higher ground [1].")) as client:
        response = client.post("/ask", json={"question": "Flood is coming, what now?"})
    assert response.status_code == 200
    body = response.json()
    assert body["refused"] is False
    assert body["answer"] == "Move to higher ground [1]."
    assert body["citations"][0]["url"] == "https://example.gov.in/doc-1"
    assert "112" in body["disclaimer"]


def test_ask_validates_input() -> None:
    with make_client(FakeLLM()) as client:
        assert client.post("/ask", json={"question": ""}).status_code == 422
        assert client.post("/ask", json={}).status_code == 422
