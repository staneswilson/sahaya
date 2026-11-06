import pytest

from api.agents.router import RouterAgent
from api.kerala import extract_location, normalise_district
from api.tests.fakes import FakeLLM


def test_kerala_location_extraction_and_taluk_inference() -> None:
    assert normalise_district("Trichur") == "Thrissur"
    assert extract_location("Nearest relief camp to Chalakudy?") == ("Thrissur", "Chalakudy")
    assert extract_location("തൃശ്ശൂരിൽ ഇന്ന് റെഡ് അലർട്ട് ഉണ്ടോ?") == ("Thrissur", None)


@pytest.mark.anyio
async def test_router_classifies_intents_and_applies_memory_defaults() -> None:
    router = RouterAgent()

    guidance = await router.route("What should I do if water enters my house?")
    assert guidance.intent == "guidance"
    assert guidance.needs_rag and not guidance.needs_live

    live = await router.route(
        "Is there a red alert today?", memory_district="Thrissur", memory_lang="ml"
    )
    assert live.intent == "live_status"
    assert live.district == "Thrissur"
    assert live.lang == "ml"
    assert live.needs_live

    multi = await router.route("Open camps in taluks under red alert in Thrissur")
    assert multi.intent == "multi_hop"
    assert multi.needs_graph and multi.needs_live and multi.needs_rag

    oos = await router.route("Who won the cricket match yesterday?")
    assert oos.intent == "out_of_scope"
    assert not oos.needs_rag and not oos.needs_live and not oos.needs_graph


@pytest.mark.anyio
async def test_router_llm_mode_with_fallback() -> None:
    llm = FakeLLM(
        '{"intent": "location", "district": "Alappuzha", "taluk": "Kuttanad", "hazards": ["flood"]}'
    )
    router = RouterAgent(llm, use_llm=True)
    out = await router.route("Where is the camp?")
    assert out.intent == "location"
    assert out.district == "Alappuzha"
    assert out.taluk == "Kuttanad"
    assert out.needs_graph

    bad_router = RouterAgent(FakeLLM("not-json"), use_llm=True)
    fallback = await bad_router.route("Flood safety kit?")
    assert fallback.intent == "guidance"
