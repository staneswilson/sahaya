# Sahaya

**Climate disasters hit hardest where people speak languages AI ignores.**
Sahaya answers questions about floods, cyclones and landslides in Kerala, in
Malayalam or English, only from official sources. It cites every claim, shows
when live data was fetched, and says "I don't know" instead of guessing.

> Not an official warning system. Follow instructions from KSDMA, district
> authorities and emergency services. In an emergency call **112**.

- **Live demo:** _add the Render URLs after deploying (see [docs/deploy-render.md](docs/deploy-render.md))_
- **Demo GIF:** _record one with the MCP server connected to a desktop assistant ([mcp_servers/README.md](mcp_servers/README.md))_

Status: **phase 2** (multi-agent pipeline, A2A, verifier, opt-in memory, GraphRAG, Go ingestion, GraphQL dashboard, Telegram bot) of a four-phase plan.

## What it does

| Question | How it is answered |
|---|---|
| "What should I do if water enters my house?" | Hybrid retrieval over NDMA / KSDMA guidelines, answer cites the chunks |
| "Is there a red alert in Thrissur today?" | LLM calls `get_district_alerts` on the MCP server; answer cites the live feed and its fetch time |
| "വീട്ടിൽ വെള്ളം കയറിയാൽ എന്ത് ചെയ്യണം?" | Same pipeline; BGE-M3 retrieves English or Malayalam chunks, answer is in Malayalam |
| "Who will win the election?" | Refusal pointing to KSDMA and 112 |

## Architecture (phase 1)

```mermaid
flowchart LR
  web[Next.js page] -->|POST /ask| api[FastAPI /ask]
  api --> ret[Hybrid retrieval<br/>pgvector cosine + full-text, RRF]
  ret --> pg[(Postgres + pgvector<br/>BGE-M3 chunks)]
  api --> llm[LLM<br/>Gemini or Groq]
  llm -->|tool calls| mcp[sahaya-live MCP server]
  mcp --> cache[(Cached official feeds<br/>S3 / data/live)]
  api --> guard[Citation guard<br/>drop uncited sentences, refuse if empty]
  guard --> web
```

1. **Retrieve.** The question is embedded with BGE-M3 (one space for both
   languages). The top 20 by cosine similarity and the top 20 by Postgres
   full-text search are fused with reciprocal rank fusion; the best 6 are kept.
2. **Answer with tools.** The LLM sees the 6 chunks as numbered sources and may
   call the MCP tools (alerts, river levels, relief camps). Each tool result
   becomes another numbered source.
3. **Guard.** Every sentence must cite a source that was actually shown.
   Uncited sentences are dropped; if nothing survives, the user gets a refusal.
4. **Respond.** Answer, the citations it actually used (with fetch time for
   live data), and the safety disclaimer, in the question's language.

## Run locally

Needs Python 3.11 with [uv](https://docs.astral.sh/uv/), Docker, Node 20.

```bash
cp .env.example .env               # add GEMINI_API_KEY (or GROQ_API_KEY) and HF_TOKEN
docker compose up --build          # postgres+pgvector :5432, api :8000, mcp :8001

uv sync --extra local-embeddings   # BGE-M3 locally; or set EMBEDDING_PROVIDER=hf_api
uv run python -m api.rag.download  # fetch documents listed in data/manifest.toml
uv run python -m api.rag.ingest    # extract, chunk, embed, load into pgvector
uv run python -m eval.retrieval_check

curl -s localhost:8000/ask -H 'content-type: application/json' \
  -d '{"question": "What should I do if water enters my house?"}'

cd web && npm install && npm run dev   # http://localhost:3000
```

Tests and lint: `uv run pytest` and `uv run ruff check .`. The database test
runs when `TEST_DATABASE_URL` points at a Postgres with pgvector (CI provides one).

## Repository

```
api/            FastAPI gateway (/ask, /graphql, /memory), 5 agents, A2A, RAG, GraphRAG, memory
mcp_servers/    sahaya-live MCP server: alerts/, camps/, cyclone_model/
ingest/         Go 1.22 scheduled fetchers, cleaners, S3/Neo4j/Postgres supersede loaders
bot/            Telegram bot (text in phase 2, voice notes in phase 3)
data/           manifest.toml, live_sources.json, kerala_admin.json; raw/ and live/ stay local
eval/           60-question test set (30 en, 30 ml), retrieval and Malayalam-strategy scripts
web/            Next.js chat UI + /dashboard (volunteer GraphQL dashboard)
render.yaml     Render Blueprint: api, mcp, web (the deployment in use)
infra/          AWS CloudFormation, kept for reference and switched off
docs/           sources.md (terms of use), safety.md (rules and where they are enforced)
```

## Results

| Measure | Value | Notes |
|---|---|---|
| Retrieval hit@6, English | _not measured yet_ | `python -m eval.retrieval_check` after ingesting the manifest |
| Retrieval hit@6, Malayalam | _not measured yet_ | same |
| Malayalam strategy | _undecided_ | `python -m eval.compare_ml_strategies`, scored by a native speaker |

Update this table every week with measured numbers only.

## Limitations

- The document manifest lists the planned NDMA / KSDMA / IMD documents, but
  their URLs must be filled in after checking each publisher's terms
  (`docs/sources.md`).
- Live data tools read cached feeds; the fetchers that fill those caches are
  the Go ingestion service in phase 2. Until then the tools truthfully report
  that live data is unavailable.
- Phase 1's guard checks that each sentence cites a real source, not that the
  source supports it. The verifier agent in phase 2 adds that check.
- PDF text extraction of older Malayalam documents can be garbled (legacy
  fonts); check extracted text before ingesting.
- Romanised Malayalam ("vellam kayari") is detected as English.
- The Malayalam test questions, refusal and disclaimer text were drafted by
  the author and still need review by a native speaker.
- Render's free services sleep when idle; the first request after that can take up to a minute.

## Sources

Guidance and data come from the Kerala State Disaster Management Authority
(sdma.kerala.gov.in), the India Meteorological Department
(mausam.imd.gov.in), the National Disaster Management Authority
(ndma.gov.in) and the Central Water Commission (cwc.gov.in). Each answer links
the exact document or feed it used. See [docs/sources.md](docs/sources.md).

## License

MIT
