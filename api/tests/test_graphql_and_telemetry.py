from contextlib import asynccontextmanager

from fastapi.testclient import TestClient

from api.agents.pipeline import SahayaPipeline
from api.config import get_settings
from api.main import create_app
from api.memory import InMemoryUserMemory
from api.rag.embeddings import HashEmbedder
from api.telemetry import InMemoryTelemetry, sanitise_question
from api.tests.fakes import FakeLLM, FakeRetriever, chunk


def test_sanitise_question_strips_pii() -> None:
    q = "Help me at +91 9876543210 or mail foo@bar.com in Thrissur"
    cleaned = sanitise_question(q)
    assert "9876543210" not in cleaned
    assert "foo@bar.com" not in cleaned


def test_graphql_dashboard_and_memory_endpoints(monkeypatch) -> None:
    monkeypatch.setenv("MEMORY_SECRET", "unit-test-secret")
    monkeypatch.setenv("BOT_SECRET", "unit-bot-secret")
    get_settings.cache_clear()

    telemetry = InMemoryTelemetry(
        alerts_payload={
            "source": {"name": "KSDMA", "url": "https://sdma.kerala.gov.in"},
            "fetched_at": "2026-07-01T06:00:00+05:30",
            "records": [{"district": "Thrissur", "level": "red", "hazard": "heavy rain"}],
        }
    )
    memory = InMemoryUserMemory(HashEmbedder())
    llm = FakeLLM(
        "Move to higher ground [1].",
        '{"verdicts": [{"index": 0, "supported": true}]}',
    )

    @asynccontextmanager
    async def factory():
        p = SahayaPipeline(
            FakeRetriever([chunk(1, "Move to higher ground during a flood.")]),
            llm,
            memory=memory,
            query_logger=telemetry,
        )
        p._dashboard_store = telemetry  # type: ignore[attr-defined]
        yield p

    with TestClient(create_app(factory)) as client:
        tok = client.post("/session").json()["user_token"]

        # Unauthenticated explicit user_id is rejected (prevents cross-user probing).
        bad_ask = client.post("/ask", json={"question": "Flood?", "user_id": "tg:1"})
        assert bad_ask.status_code == 403

        # Consent + ask + trace.
        assert (
            client.post(
                "/memory/consent",
                json={"consented": True},
                headers={"X-Sahaya-User-Token": tok},
            ).status_code
            == 200
        )
        ask_res = client.post(
            "/ask",
            json={"question": "Flood in Thrissur, what should I do?", "include_trace": True},
            headers={"X-Sahaya-User-Token": tok},
        )
        assert ask_res.status_code == 200
        body = ask_res.json()
        assert not body["refused"]
        assert body["trace"] and len(body["trace"]) >= 4

        # Refused out-of-scope query shows up in GraphQL refusedQuestions.
        client.post("/ask", json={"question": "Who won the cricket?"})

        gql = client.post(
            "/graphql",
            json={
                "query": """
                    {
                      alertsByDistrict(district: "Thrissur") { district level stale }
                      topQuestions { question count }
                      refusedQuestions { question count }
                      feedStatus {
                        totalQueries
                        totalRefusals
                        alertsAvailable
                        riverLevelsAvailable
                        reliefCampsAvailable
                      }
                    }
                """
            },
        )
        assert gql.status_code == 200
        data = gql.json()["data"]
        assert data["alertsByDistrict"][0]["level"] == "red"
        assert data["feedStatus"]["totalQueries"] == 2
        assert data["feedStatus"]["totalRefusals"] == 1
        assert data["feedStatus"]["alertsAvailable"] is True
        assert data["feedStatus"]["riverLevelsAvailable"] is False
        assert data["feedStatus"]["reliefCampsAvailable"] is False
        assert data["refusedQuestions"][0]["question"] == "Who won the cricket?"

        # DELETE /memory wipes memory.
        assert client.delete("/memory", headers={"X-Sahaya-User-Token": tok}).status_code == 200

        # Maintenance purge endpoint enforces ingest secret.
        monkeypatch.setenv("INGEST_SECRET", "ing-sec")
        get_settings.cache_clear()
        assert client.post("/internal/maintenance/purge-memory").status_code == 403
        purge = client.post(
            "/internal/maintenance/purge-memory",
            headers={"X-Sahaya-Ingest-Secret": "ing-sec"},
        )
        assert purge.status_code == 200 and purge.json() == {"purged": 0}

    get_settings.cache_clear()
