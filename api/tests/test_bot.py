import httpx
import pytest
from fastapi.testclient import TestClient

from bot.sahaya_bot import SahayaApiClient, build_application
from bot.webhook import create_webhook_app


@pytest.mark.anyio
async def test_bot_api_client_sends_bot_secret_and_scoped_user_id() -> None:
    seen: list[tuple[str, str, str | None]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(
            (request.method, str(request.url.path), request.headers.get("X-Sahaya-Bot-Secret"))
        )
        if request.url.path == "/ask":
            return httpx.Response(200, json={"text": "Move up [1].", "consent_prompt": None})
        if request.url.path == "/memory/consent":
            return httpx.Response(200, json={"consented": True})
        if request.url.path == "/memory":
            return httpx.Response(200, json={"deleted": 1, "ok": True})
        return httpx.Response(404)

    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    try:
        client = SahayaApiClient("http://api.local", bot_secret="sec", http=http)
        assert (await client.ask(42, "Flood?"))["text"] == "Move up [1]."
        assert (await client.set_consent(42, True))["consented"] is True
        assert (await client.forget(42))["ok"] is True
        assert seen == [
            ("POST", "/ask", "sec"),
            ("POST", "/memory/consent", "sec"),
            ("DELETE", "/memory", "sec"),
        ]
    finally:
        await http.aclose()


def test_build_application_registers_handlers() -> None:
    app = build_application("123:ABC", SahayaApiClient("http://api.local"))
    assert len(app.handlers[0]) == 5


class _FakePTBApp:
    bot = None

    def __init__(self) -> None:
        self.updates: list[object] = []

    async def initialize(self) -> None:
        return None

    async def shutdown(self) -> None:
        return None

    async def process_update(self, update: object) -> None:
        self.updates.append(update)


def test_webhook_app_health_and_secret_guard() -> None:
    fake = _FakePTBApp()
    app = create_webhook_app(webhook_secret="wh-sec", ptb_app=fake)
    with TestClient(app) as client:
        assert client.get("/health").json() == {"status": "ok"}
        assert client.post("/webhook", json={"update_id": 1}).status_code == 403
        ok = client.post(
            "/webhook",
            json={"update_id": 1},
            headers={"X-Telegram-Bot-Api-Secret-Token": "wh-sec"},
        )
        assert ok.status_code == 200 and ok.json() == {"ok": True}
    assert len(fake.updates) == 1


def test_webhook_rejects_everything_when_no_secret_is_configured(monkeypatch) -> None:
    monkeypatch.delenv("TELEGRAM_WEBHOOK_SECRET", raising=False)
    fake = _FakePTBApp()
    with TestClient(create_webhook_app(webhook_secret=None, ptb_app=fake)) as client:
        response = client.post(
            "/webhook",
            json={"update_id": 1},
            headers={"X-Telegram-Bot-Api-Secret-Token": "anything"},
        )
    assert response.status_code == 503
    assert fake.updates == []
