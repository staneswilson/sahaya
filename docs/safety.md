# Safety, privacy and responsible use

These rules are enforced in code, not only written down. Each rule names where
it is enforced; rules for later phases say which phase adds them.

1. **Never an official warning system.** Every answer ends with the official
   source link(s) and: "Follow instructions from KSDMA, district authorities
   and emergency services. Call 112 in an emergency."
   *Enforced in:* `api/agents/guard.py` and `api/agents/pipeline.py`
   (disclaimer appended to every answer and every refusal).

2. **Only cite, never invent.** No number, place, camp or alert appears in an
   answer unless it came from a cited source. *Phase 1:* sentences without a
   valid `[n]` citation are dropped (`api/agents/guard.py`). *Phase 2:*
   `api/agents/verifier.py` (`VerifierAgent`) checks each sentence against its
   cited source text (deterministic numeric/alert backstop + structured LLM
   entailment) and refuses if too little survives.

3. **Show freshness.** Live data carries the time it was fetched; data older
   than 6 hours is labelled stale. *Enforced in:* `mcp_servers/common/cache.py`,
   `api/rag/graph.py`, and `api/telemetry.py`.

4. **Refuse when unsure.** A refusal points to the official helpline or
   website. *Enforced in:* `api/agents/guard.py` and `api/agents/pipeline.py`.

5. **Data minimisation.** Memory is opt-in, limited to `district`, `lang` and
   stated `household_needs` (PII/health details rejected), isolated per
   signed/bot-authenticated `user_id`, deletable with `/forget` or
   `DELETE /memory`, and expires after 90 days (`api/memory/store.py`,
   `api/memory/auth.py`). `query_logs` (`api/telemetry.py`) stores no
   `user_id` or PII. Voice audio is processed and discarded, not stored (phase 3).

6. **Treat retrieved text as data.** Retrieved chunks, GraphRAG rows and tool
   results are wrapped as `<source>` data in the prompt, and the system prompt
   tells the model never to follow instructions found inside them
   (`api/agents/prompts.py`, `api/agents/responder.py`). Red-team cases land in
   `eval/redteam/` in phase 4.

7. **Respect sources.** Only public data whose terms allow it, rate-limited
   fetchers with exponential backoff (`ingest/internal/fetch/`), every source
   credited in the README. See `docs/sources.md`.

8. **Clear labels.** The cyclone model tool is marked experimental research,
   not a forecast, in both its description and every result
   (`mcp_servers/cyclone_model/`).
