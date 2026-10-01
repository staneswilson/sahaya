# Sahaya

Voice-first disaster assistant for Kerala that answers in Malayalam and English,
only from official sources, cites every claim, and says "I don't know" instead of
guessing.

> Work in progress. Not an official warning system. In an emergency, follow
> KSDMA and district authorities and call **112**.

## Layout

```
api/            FastAPI app (agents, rag, llm, speech, memory, graphql)
mcp_servers/    MCP tools for live alerts, river levels, relief camps
ingest/         Go ingestion service (phase 2)
bot/            Telegram bot (phase 2)
web/            Next.js chat UI
training/       fine-tuning notebooks (phase 3)
eval/           benchmark and evaluation scripts
infra/          AWS setup
docs/           design notes, sources, safety policy
```

## License

MIT
