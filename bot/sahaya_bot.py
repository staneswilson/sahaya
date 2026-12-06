"""Sahaya Telegram bot (Phase 2: text questions, consent inline buttons, /forget).

Talks strictly to the FastAPI gateway (POST /ask, POST /memory/consent, DELETE /memory).
Never calls an LLM or external source directly.
"""

import logging
import os

import httpx
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

log = logging.getLogger("sahaya.bot")

WELCOME_TEXT = (
    "Welcome to Sahaya. Ask any flood, cyclone, or landslide question in Malayalam or English.\n"
    "Not an official warning system — call 112 in an emergency.\n"
    "Use /forget at any time to delete remembered preferences."
)


class SahayaApiClient:
    """Thin HTTP client wrapping the Sahaya FastAPI endpoints."""

    def __init__(
        self,
        base_url: str,
        *,
        bot_secret: str = "",
        http: httpx.AsyncClient | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._headers = {"X-Sahaya-Bot-Secret": bot_secret} if bot_secret else {}
        self._http = http

    async def ask(self, chat_id: int, question: str) -> dict:
        payload = {"question": question, "user_id": f"tg:{chat_id}"}
        if self._http is not None:
            r = await self._http.post(f"{self._base_url}/ask", json=payload, headers=self._headers)
            r.raise_for_status()
            return r.json()
        # Below the bot Lambda's 60 s timeout, so a slow answer fails cleanly instead of
        # being cut off and re-delivered by Telegram's webhook retry.
        async with httpx.AsyncClient(timeout=50.0) as client:
            r = await client.post(f"{self._base_url}/ask", json=payload, headers=self._headers)
            r.raise_for_status()
            return r.json()

    async def set_consent(self, chat_id: int, consented: bool) -> dict:
        payload = {"consented": consented, "user_id": f"tg:{chat_id}"}
        if self._http is not None:
            r = await self._http.post(
                f"{self._base_url}/memory/consent", json=payload, headers=self._headers
            )
            r.raise_for_status()
            return r.json()
        async with httpx.AsyncClient(timeout=15.0) as client:
            r = await client.post(
                f"{self._base_url}/memory/consent", json=payload, headers=self._headers
            )
            r.raise_for_status()
            return r.json()

    async def forget(self, chat_id: int) -> dict:
        params = {"user_id": f"tg:{chat_id}"}
        if self._http is not None:
            r = await self._http.delete(
                f"{self._base_url}/memory", params=params, headers=self._headers
            )
            r.raise_for_status()
            return r.json()
        async with httpx.AsyncClient(timeout=15.0) as client:
            r = await client.delete(
                f"{self._base_url}/memory", params=params, headers=self._headers
            )
            r.raise_for_status()
            return r.json()


def build_application(
    token: str,
    api_client: SahayaApiClient,
) -> Application:
    app = Application.builder().token(token).build()

    async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if update.message:
            await update.message.reply_text(WELCOME_TEXT)

    async def forget(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message or not update.effective_chat:
            return
        await api_client.forget(update.effective_chat.id)
        await update.message.reply_text(
            "Deleted all remembered preferences (district, language, and household needs)."
        )

    async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message or not update.message.text or not update.effective_chat:
            return
        question = update.message.text.strip()
        if len(question) < 2:
            await update.message.reply_text("Please send a longer question.")
            return
        try:
            data = await api_client.ask(update.effective_chat.id, question)
        except Exception as exc:
            log.warning("API call failed: %s", exc)
            await update.message.reply_text(
                "Sahaya is temporarily unavailable. Check https://sdma.kerala.gov.in or call 112."
            )
            return

        await update.message.reply_text(data["text"])
        if data.get("consent_prompt"):
            reply_markup = InlineKeyboardMarkup(
                [
                    [
                        InlineKeyboardButton("Yes, remember", callback_data="consent:yes"),
                        InlineKeyboardButton("No thanks", callback_data="consent:no"),
                    ]
                ]
            )
            await update.message.reply_text(data["consent_prompt"], reply_markup=reply_markup)

    async def handle_consent(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        query = update.callback_query
        if not query or not update.effective_chat:
            return
        await query.answer()
        consented = query.data == "consent:yes"
        await api_client.set_consent(update.effective_chat.id, consented)
        await query.edit_message_text(
            "Saved: I will remember your district and language."
            if consented
            else "Okay, I will not remember your preferences."
        )

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", start))
    app.add_handler(CommandHandler("forget", forget))
    app.add_handler(CallbackQueryHandler(handle_consent, pattern=r"^consent:(yes|no)$"))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text))
    return app


def main() -> None:
    token = os.environ["TELEGRAM_BOT_TOKEN"]
    api_url = os.environ.get("SAHAYA_API_URL", "http://localhost:8000")
    bot_secret = os.environ.get("BOT_SECRET", "")
    app = build_application(token, SahayaApiClient(api_url, bot_secret=bot_secret))
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
