# Safety, privacy and responsible use

These rules are enforced in code, not only written down. Each rule names where
it is enforced; rules for later phases say which phase adds them.

1. **Never an official warning system.** Every answer ends with the official
   source link(s) and: "Follow instructions from KSDMA, district authorities
   and emergency services. Call 112 in an emergency."
   *Enforced in:* `api/agents/guard.py` (disclaimer appended to every answer
   and every refusal).

2. **Only cite, never invent.** No number, place, camp or alert appears in an
   answer unless it came from a cited source. *Phase 1:* sentences without a
   valid `[n]` citation are dropped; an answer with no valid citation becomes
   a refusal (`api/agents/guard.py`). *Phase 2:* the verifier agent checks
   each sentence against its cited chunk.

3. **Show freshness.** Live data carries the time it was fetched; data older
   than 6 hours is labelled stale. *Enforced in:* `mcp_servers/common/cache.py`.

4. **Refuse when unsure.** A refusal points to the official helpline or
   website. *Enforced in:* `api/agents/guard.py`.

5. **Data minimisation.** Memory is opt-in, limited to district, language and
   stated household needs, deletable with `/forget`, and expires after 90
   days (phase 2). Voice audio is processed and discarded, not stored
   (phase 3). Phase 1 stores no user data at all.

6. **Treat retrieved text as data.** Retrieved chunks and tool results are
   wrapped as data in the prompt, and the system prompt tells the model never
   to follow instructions found inside them (`api/agents/prompts.py`). Red-team
   cases land in `eval/redteam/` in phase 4.

7. **Respect sources.** Only public data whose terms allow it, rate-limited
   fetchers, every source credited in the README. See `docs/sources.md`.

8. **Clear labels.** The cyclone model tool is marked experimental research,
   not a forecast, in both its description and every result
   (`mcp_servers/cyclone_model/`).
