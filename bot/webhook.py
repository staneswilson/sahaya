"""FastAPI webhook entrypoint for deploying the Telegram bot on AWS Lambda."""

import hmac
import os
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Header, HTTPException, Request
from telegram import Update

from api.aws_secrets import load_ssm_secrets
from bot.sahaya_bot import SahayaApiClient, build_application


def create_webhook_app(
    *,
    token: str | None = None,
    api_url: str | None = None,
    bot_secret: str | None = None,
    webhook_secret: str | None = None,
    ptb_app: Any = None,
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        load_ssm_secrets()
        resolved_wh_secret = webhook_secret or os.environ.get("TELEGRAM_WEBHOOK_SECRET", "")
        if ptb_app is not None:
            resolved_ptb = ptb_app
        else:
            resolved_token = token or os.environ["TELEGRAM_BOT_TOKEN"]
            resolved_api_url = api_url or os.environ.get("SAHAYA_API_URL", "http://localhost:8000")
            resolved_bot_secret = bot_secret or os.environ.get("BOT_SECRET", "")
            resolved_ptb = build_application(
                resolved_token,
                SahayaApiClient(resolved_api_url, bot_secret=resolved_bot_secret),
            )
        await resolved_ptb.initialize()
        app.state.ptb_app = resolved_ptb
        app.state.webhook_secret = resolved_wh_secret
        try:
            yield
        finally:
            await resolved_ptb.shutdown()

    app = FastAPI(title="Sahaya Telegram Bot Webhook", version="0.2.0", lifespan=lifespan)

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/webhook")
    async def webhook(
        request: Request,
        x_telegram_bot_api_secret_token: str | None = Header(default=None),
    ) -> dict[str, bool]:
        expected = request.app.state.webhook_secret
        if not expected:
            # Fail closed: without a secret anyone who finds the URL could post fake updates.
            raise HTTPException(503, "Webhook secret is not configured.")
        if not x_telegram_bot_api_secret_token or not hmac.compare_digest(
            x_telegram_bot_api_secret_token, expected
        ):
            raise HTTPException(403, "Invalid Telegram webhook secret.")
        data = await request.json()
        ptb_app = request.app.state.ptb_app
        update = Update.de_json(data, ptb_app.bot)
        await ptb_app.process_update(update)
        return {"ok": True}

    return app


app = create_webhook_app()
