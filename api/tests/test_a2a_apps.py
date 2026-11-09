from fastapi.testclient import TestClient

from api.agents.live_data_app import create_live_data_a2a_app
from api.agents.retrieval_app import create_retrieval_a2a_app
from api.tests.fakes import FakeLLM, FakeRetriever, chunk
from api.tools import NoTools


def test_retrieval_and_live_data_a2a_apps_serve_health_and_cards() -> None:
    ret_app = create_retrieval_a2a_app(retriever=FakeRetriever([chunk(1, "Keep dry.")]))
    live_app = create_live_data_a2a_app(toolbox=NoTools(), llm=FakeLLM())

    with TestClient(ret_app) as rc:
        assert rc.get("/health").json() == {"status": "ok", "agent": "sahaya-retrieval"}
        card = rc.get("/.well-known/agent-card.json")
        assert card.status_code == 200
        assert card.json()["name"] == "sahaya-retrieval"

    with TestClient(live_app) as lc:
        assert lc.get("/health").json() == {"status": "ok", "agent": "sahaya-live-data"}
        card = lc.get("/.well-known/agent-card.json")
        assert card.status_code == 200
        assert card.json()["name"] == "sahaya-live-data"
