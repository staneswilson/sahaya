"""Verifier agent: checks every drafted sentence against its cited SourceItem(s).

Enforces docs/safety.md Rule 2:
1. Syntactic citation guard (api/agents/guard.py) strips uncited/out-of-range claims.
2. Semantic verification checks each surviving sentence against its cited source text(s)
   via a batched structured LLM call, backed by deterministic numeric/alert verification.
3. If too little survives (0 sentences or < min_survival_ratio), returns a refusal.
"""

import json
import re
from dataclasses import dataclass, field

from api.agents.contracts import SourceItem
from api.agents.guard import enforce_citations, split_sentences
from api.llm import LLM, Message

_CITE_NUM = re.compile(r"\[(\d+)\]")
_NUMBER_TOKEN = re.compile(r"\b\d+(?:\.\d+)?\b")
_ALERT_COLOUR = re.compile(r"\b(red|orange|yellow|green)\s+alert\b", re.IGNORECASE)
_ML_ALERT_COLOURS: dict[str, str] = {
    "റെഡ് അലർട്ട്": "red",
    "റെഡ് അലർട്ട": "red",
    "ഓറഞ്ച് അലർട്ട്": "orange",
    "ഓറഞ്ച് അലർട്ട": "orange",
    "യെല്ലോ അലർട്ട്": "yellow",
    "യെല്ലോ അലർട്ട": "yellow",
    "ഗ്രീൻ അലർട്ട്": "green",
    "ഗ്രീൻ അലർട്ട": "green",
}

_VERIFIER_SYSTEM = """\
You are a strict factual verification judge for disaster safety responses.
For each numbered sentence, decide whether EVERY factual claim (numbers, alert levels, \
locations, camp names, actions, dates) is explicitly supported by its cited SOURCE texts.
Never allow outside knowledge or extrapolation.
Respond ONLY with JSON:
{"verdicts": [{"index": 0, "supported": true, "reason": "brief"}]}"""


@dataclass
class VerificationResult:
    text: str
    cited: list[int] = field(default_factory=list)
    refused: bool = False
    dropped: list[str] = field(default_factory=list)
    used_llm: bool = False


def _deterministic_claim_ok(sentence: str, cited_sources: list[SourceItem]) -> bool:
    """Hard backstop: numbers and alert colours in a sentence must appear in cited sources."""
    combined = " ".join(s.content.lower() for s in cited_sources)
    clean_sentence = _CITE_NUM.sub("", sentence)

    for num in _NUMBER_TOKEN.findall(clean_sentence):
        if num == "112":
            continue
        if num not in combined:
            return False

    if not all(colour.lower() in combined for colour in _ALERT_COLOUR.findall(clean_sentence)):
        return False

    for ml_phrase, en_colour in _ML_ALERT_COLOURS.items():
        if ml_phrase in clean_sentence and en_colour not in combined and ml_phrase not in combined:
            return False

    return True


def _extract_sentences(text: str) -> list[tuple[str, str]]:
    """Return [(line_prefix, sentence), ...] preserving bullet lines."""
    items: list[tuple[str, str]] = []
    for line in text.splitlines():
        if not line.strip():
            continue
        bullet = re.match(r"^\s*([-*•]|\d+[.)])\s+", line)
        prefix = bullet.group(0) if bullet else ""
        for sentence in split_sentences(line[len(prefix) :]):
            items.append((prefix, sentence))
    return items


class VerifierAgent:
    """Checks every drafted sentence against the exact text of its cited sources."""

    def __init__(self, llm: LLM | None = None, *, min_survival_ratio: float = 0.5) -> None:
        self._llm = llm
        self._min_survival_ratio = min_survival_ratio

    async def verify(self, draft: str, sources: list[SourceItem]) -> VerificationResult:
        guarded = enforce_citations(draft, n_sources=len(sources))
        if guarded.refused:
            return VerificationResult(text="", refused=True, dropped=guarded.dropped)

        items = _extract_sentences(guarded.text)
        if not items:
            return VerificationResult(text="", refused=True, dropped=guarded.dropped)

        # Deterministic check first on every sentence.
        surviving_idx: list[int] = []
        dropped = list(guarded.dropped)
        for idx, (_, sentence) in enumerate(items):
            cite_ids = [int(n) for n in _CITE_NUM.findall(sentence) if 1 <= int(n) <= len(sources)]
            cited_objs = [sources[n - 1] for n in cite_ids]
            if not cited_objs or not _deterministic_claim_ok(sentence, cited_objs):
                dropped.append(sentence)
            else:
                surviving_idx.append(idx)

        used_llm = False
        if self._llm is not None and surviving_idx:
            llm_verdicts = await self._verify_with_llm(
                [(i, items[i][1]) for i in surviving_idx], sources
            )
            if llm_verdicts is not None:
                used_llm = True
                kept_idx: list[int] = []
                for idx in surviving_idx:
                    if llm_verdicts.get(idx, False):
                        kept_idx.append(idx)
                    else:
                        dropped.append(items[idx][1])
                surviving_idx = kept_idx

        total_candidates = len(items) + len(guarded.dropped)
        ratio = (len(surviving_idx) / total_candidates) if total_candidates > 0 else 0.0
        if not surviving_idx or (total_candidates > 0 and ratio < self._min_survival_ratio):
            return VerificationResult(text="", refused=True, dropped=dropped, used_llm=used_llm)

        # Reassemble lines and collect surviving citation numbers in order.
        rebuilt_lines: list[str] = []
        cited: list[int] = []
        for idx in surviving_idx:
            prefix, sentence = items[idx]
            rebuilt_lines.append(f"{prefix}{sentence}")
            for n in _CITE_NUM.findall(sentence):
                num = int(n)
                if num not in cited:
                    cited.append(num)

        return VerificationResult(
            text="\n".join(rebuilt_lines),
            cited=cited,
            refused=False,
            dropped=dropped,
            used_llm=used_llm,
        )

    async def _verify_with_llm(
        self, sentences: list[tuple[int, str]], sources: list[SourceItem]
    ) -> dict[int, bool] | None:
        blocks = []
        for idx, sentence in sentences:
            cite_ids = sorted(
                {int(n) for n in _CITE_NUM.findall(sentence) if 1 <= int(n) <= len(sources)}
            )
            src_text = "\n".join(f"[{n}] {sources[n - 1].content}" for n in cite_ids)
            blocks.append(f"ITEM {idx}:\nSENTENCE: {sentence}\nSOURCES:\n{src_text}")

        try:
            resp = await self._llm.complete(  # type: ignore[union-attr]
                [
                    Message("system", _VERIFIER_SYSTEM),
                    Message("user", "\n\n".join(blocks)),
                ],
                temperature=0.0,
            )
            raw = resp.text.strip()
            # Strip optional markdown code fences if a provider wraps JSON.
            if raw.startswith("```"):
                raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.DOTALL).strip()
            data = json.loads(raw)
            return {
                int(v["index"]): bool(v["supported"])
                for v in data.get("verdicts", [])
                if "index" in v and "supported" in v
            }
        except Exception:
            # Fail back to deterministic verification already passed for these items.
            return None
