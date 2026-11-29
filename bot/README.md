# bot

Telegram bot (text in Phase 2, voice notes in Phase 3). Talks strictly to the
FastAPI gateway (`POST /ask`, `POST /memory/consent`, `DELETE /memory`); it
never calls an LLM or data source directly.

## Run locally

```bash
export TELEGRAM_BOT_TOKEN=...
export SAHAYA_API_URL=http://localhost:8000
export BOT_SECRET=change-me
uv run python -m bot.sahaya_bot
```
