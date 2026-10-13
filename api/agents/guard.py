"""Post-generation checks that run on every draft before it reaches a user.

Phase 1 rule: a sentence survives only if it cites at least one source that
was actually shown to the model. Anything else is dropped, and a draft with
nothing left becomes a refusal. (Phase 2 adds a verifier agent that also
checks the sentence against the text of the source it cites.)
"""

import re
from dataclasses import dataclass, field

from api.agents.prompts import NO_ANSWER
from api.lang import Lang

_CITATION = re.compile(r"\s*\[(\d+)\]")
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?।])\s+")
_LEADING_CITATIONS = re.compile(r"^(\s*\[\d+\])+")

# Malayalam strings were drafted by the author; have a native speaker review
# any change to them (docs/safety.md, rule 1).
DISCLAIMERS: dict[Lang, str] = {
    "en": (
        "Follow instructions from KSDMA, district authorities and emergency services. "
        "Call 112 in an emergency."
    ),
    "ml": (
        "കെഎസ്‌ഡിഎംഎ, ജില്ലാ ഭരണകൂടം, അടിയന്തര സേവനങ്ങൾ എന്നിവയുടെ നിർദ്ദേശങ്ങൾ "
        "പാലിക്കുക. അടിയന്തര സാഹചര്യത്തിൽ 112-ൽ വിളിക്കുക."
    ),
}
REFUSALS: dict[Lang, str] = {
    "en": (
        "I don't have verified information on that. Please check the Kerala State "
        "Disaster Management Authority website (https://sdma.kerala.gov.in) or call "
        "112 in an emergency."
    ),
    "ml": (
        "ഇതിനെക്കുറിച്ച് സ്ഥിരീകരിച്ച വിവരങ്ങൾ എന്റെ പക്കൽ ഇല്ല. ദയവായി കേരള സംസ്ഥാന "
        "ദുരന്ത നിവാരണ അതോറിറ്റിയുടെ വെബ്സൈറ്റ് (https://sdma.kerala.gov.in) "
        "പരിശോധിക്കുക, അല്ലെങ്കിൽ അടിയന്തര സാഹചര്യത്തിൽ 112-ൽ വിളിക്കുക."
    ),
}
DISCLAIMER = DISCLAIMERS["en"]
REFUSAL = REFUSALS["en"]


@dataclass
class GuardResult:
    text: str
    cited: list[int] = field(default_factory=list)
    refused: bool = False
    dropped: list[str] = field(default_factory=list)


def _split_sentences(line: str) -> list[str]:
    parts = _SENTENCE_SPLIT.split(line.strip())
    merged: list[str] = []
    for part in parts:
        # "Move up. [1] Boil water. [2]" splits as "Move up.", "[1] Boil water.", "[2]":
        # a leading citation belongs to the sentence before it.
        lead = _LEADING_CITATIONS.match(part)
        if lead and merged:
            merged[-1] += lead.group(0)
            part = part[lead.end() :].strip()
        if part:
            merged.append(part)
    return merged


def enforce_citations(draft: str, n_sources: int) -> GuardResult:
    if not draft.strip() or NO_ANSWER in draft:
        return GuardResult(text="", refused=True)

    kept_lines: list[str] = []
    cited: list[int] = []
    dropped: list[str] = []
    for line in draft.splitlines():
        if not line.strip():
            continue
        bullet = re.match(r"^\s*([-*•]|\d+[.)])\s+", line)
        prefix = bullet.group(0) if bullet else ""
        kept: list[str] = []
        for sentence in _split_sentences(line[len(prefix) :]):
            valid = [int(n) for n in _CITATION.findall(sentence) if 1 <= int(n) <= n_sources]
            if not valid:
                dropped.append(sentence)
                continue
            # Strip citations to sources that do not exist, keep the valid ones.
            cleaned = _CITATION.sub(
                lambda m: f" [{m.group(1)}]" if 1 <= int(m.group(1)) <= n_sources else "",
                sentence,
            ).strip()
            kept.append(cleaned)
            cited.extend(n for n in valid if n not in cited)
        if kept:
            kept_lines.append(prefix + " ".join(kept))

    if not kept_lines:
        return GuardResult(text="", refused=True, dropped=dropped)
    return GuardResult(text="\n".join(kept_lines), cited=cited, dropped=dropped)
