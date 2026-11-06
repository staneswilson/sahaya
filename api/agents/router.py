"""Router agent: classifies disaster questions and extracts location/hazard entities."""

import json
import re
from typing import Any

from api.agents.contracts import Intent, RouterOutput
from api.kerala import extract_location
from api.lang import Lang, detect_language
from api.llm import LLM, Message

_DISASTER_TERMS = re.compile(
    r"(flood|cyclone|landslide|rain|monsoon|alert|warning|red\s+alert|orange\s+alert|"
    r"yellow\s+alert|river|dam|water|evacuat|relief\s+camp|shelter|camp|helpline|112|"
    r"emergency|rescue|strom|storm|wind|surge|ksdma|ndma|imd|cwc|power|electric|"
    r"വെള്ളപ്പൊക്ക|വെള്ളം|ചുഴലിക്കാറ്റ്|ഉരുൾപൊട്ടൽ|മഴ|അലർട്ട്|ക്യാമ്പ്|പുഴ|നദി|ഡാം|അപകടം|"
    r"രക്ഷാപ്രവർത്തനം|മുന്നറിയിപ്പ്|ദുരന്ത)",
    re.IGNORECASE,
)

_LIVE_ALERT_TERMS = re.compile(
    r"(today|now|current|currently|latest|active|alert|warning|red|orange|yellow|"
    r"river\s+level|water\s+level|danger\s+level|flood\s+forecast|cyclone\s+intensity|"
    r"ഇന്ന്|ഇപ്പോൾ|നിലവിലെ|അലർട്ട്|മുന്നറിയിപ്പ്|ജലനിരപ്പ്)",
    re.IGNORECASE,
)

_CAMP_LOCATION_TERMS = re.compile(
    r"(camp|relief\s+camp|shelter|nearest|where\s+is|taluk|village|open\s+camp|"
    r"ക്യാമ്പ്|ദുരിതാശ്വാസ|താലൂക്ക്|എവിടെ)",
    re.IGNORECASE,
)

_OUT_OF_SCOPE_HINT = re.compile(
    r"(cricket|election|movie|recipe|stock\s+market|bitcoin|celebrity|football|score|"
    r"capital\s+of|joke|poem|code\s+for|python\s+script)",
    re.IGNORECASE,
)

_HAZARD_PATTERNS: dict[str, re.Pattern[str]] = {
    "flood": re.compile(r"(flood|water\s+enter|inundat|river|dam|വെള്ള|പുഴ|നദി)", re.I),
    "cyclone": re.compile(r"(cyclone|storm|wind|surge|ചുഴലിക്കാറ്റ്|കാറ്റ്)", re.I),
    "landslide": re.compile(r"(landslide|mudslide|slope|crack|ഉരുൾപൊട്ടൽ|മണ്ണിടിച്ചിൽ)", re.I),
}

_ROUTER_PROMPT = """\
Classify the user's question into one intent:
- "guidance": general preparedness, do's and don'ts, safety instructions
- "live_status": current alerts, weather warnings, river water levels, cyclone intensity
- "location": relief camps, taluk/district shelter locations
- "multi_hop": combines live alert status with location/camps (e.g. "open camps under red alert")
- "out_of_scope": unrelated to disasters, weather, or emergency response in Kerala

Respond ONLY with JSON:
{"intent": "...", "district": null or string, "taluk": null or string, "station": null or string,
 "hazards": ["flood"|"cyclone"|"landslide"]}"""


def _extract_hazards(text: str) -> list[str]:
    return [h for h, pat in _HAZARD_PATTERNS.items() if pat.search(text)]


def _extract_station(text: str) -> str | None:
    m = re.search(r"(?:station|river|at|near)\s+([A-Z][a-zA-Z]+)", text)
    return m.group(1) if m else None


def classify_rule_based(
    question: str,
    *,
    lang: Lang | None = None,
    memory_district: str | None = None,
    memory_lang: Lang | None = None,
    memory_summary: str | None = None,
) -> RouterOutput:
    detected_lang: Lang = lang or memory_lang or detect_language(question)
    district, taluk = extract_location(question)
    if district is None and memory_district:
        district = memory_district

    hazards = _extract_hazards(question)
    station = _extract_station(question)
    has_live = bool(_LIVE_ALERT_TERMS.search(question))
    has_camp = bool(_CAMP_LOCATION_TERMS.search(question))
    has_disaster = bool(
        _DISASTER_TERMS.search(question) or hazards or district or taluk or has_live or has_camp
    )

    if _OUT_OF_SCOPE_HINT.search(question) or not has_disaster:
        return RouterOutput(
            intent="out_of_scope",
            lang=detected_lang,
            district=district,
            taluk=taluk,
            hazards=hazards,
            needs_rag=False,
            needs_live=False,
            needs_graph=False,
            memory_summary=memory_summary,
        )

    has_alert_word = "red" in question.lower() or "alert" in question.lower()
    if (has_camp and has_live) or (has_camp and has_alert_word):
        intent: Intent = "multi_hop"
        needs_rag, needs_live, needs_graph = True, True, True
    elif has_camp:
        intent = "location"
        needs_rag, needs_live, needs_graph = True, True, True
    elif has_live:
        intent = "live_status"
        needs_rag, needs_live, needs_graph = True, True, False
    else:
        intent = "guidance"
        needs_rag, needs_live, needs_graph = True, False, False

    return RouterOutput(
        intent=intent,
        lang=detected_lang,
        district=district,
        taluk=taluk,
        station=station,
        hazards=hazards,
        needs_rag=needs_rag,
        needs_live=needs_live,
        needs_graph=needs_graph,
        memory_summary=memory_summary,
    )


class RouterAgent:
    """Classifies intent and enriches routing with recalled user memory."""

    def __init__(self, llm: LLM | None = None, *, use_llm: bool = False) -> None:
        self._llm = llm
        self._use_llm = use_llm and llm is not None

    async def route(
        self,
        question: str,
        *,
        lang: Lang | None = None,
        memory_district: str | None = None,
        memory_lang: Lang | None = None,
        memory_summary: str | None = None,
    ) -> RouterOutput:
        base = classify_rule_based(
            question,
            lang=lang,
            memory_district=memory_district,
            memory_lang=memory_lang,
            memory_summary=memory_summary,
        )
        if not self._use_llm or self._llm is None:
            return base

        context = f"Memory context: {memory_summary}\n" if memory_summary else ""
        try:
            resp = await self._llm.complete(
                [
                    Message("system", _ROUTER_PROMPT),
                    Message("user", f"{context}Question: {question}"),
                ],
                temperature=0.0,
            )
            parsed: dict[str, Any] = json.loads(resp.text.strip())
            intent = parsed.get("intent", base.intent)
            if intent not in ("guidance", "live_status", "location", "multi_hop", "out_of_scope"):
                return base
            if intent == "out_of_scope":
                return RouterOutput(
                    intent="out_of_scope",
                    lang=base.lang,
                    district=base.district,
                    taluk=base.taluk,
                    hazards=base.hazards,
                    needs_rag=False,
                    needs_live=False,
                    needs_graph=False,
                    memory_summary=memory_summary,
                )
            return RouterOutput(
                intent=intent,
                lang=base.lang,
                district=parsed.get("district") or base.district,
                taluk=parsed.get("taluk") or base.taluk,
                station=parsed.get("station") or base.station,
                hazards=list(parsed.get("hazards") or base.hazards),
                needs_rag=True,
                needs_live=intent in ("live_status", "location", "multi_hop"),
                needs_graph=intent in ("location", "multi_hop"),
                memory_summary=memory_summary,
            )
        except Exception:
            return base
