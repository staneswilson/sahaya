import pytest

from api.agents.contracts import SourceItem
from api.agents.verifier import VerifierAgent
from api.tests.fakes import FakeLLM


def _src(text: str, *, title: str = "Official Doc") -> SourceItem:
    return SourceItem(
        kind="document",
        title=title,
        url="https://sdma.kerala.gov.in/doc",
        content=text,
    )


@pytest.mark.anyio
async def test_verifier_drops_hallucinated_numbers_and_keeps_supported() -> None:
    sources = [_src("Move to higher ground and switch off electricity.")]
    verifier = VerifierAgent(FakeLLM('{"verdicts": [{"index": 0, "supported": true}]}'))
    draft = "Move to higher ground [1]. Call 9876543210 for a free boat [1]."
    res = await verifier.verify(draft, sources)
    # 1 of 2 kept == 0.5 (>= min_survival_ratio)
    assert not res.refused
    assert res.text == "Move to higher ground [1]."
    assert len(res.dropped) == 1


@pytest.mark.anyio
async def test_verifier_refuses_when_llm_rejects_majority_of_claims() -> None:
    sources = [_src("Red alert issued for Thrissur due to heavy rainfall.")]
    verifier = VerifierAgent(
        FakeLLM(
            '{"verdicts": [{"index": 0, "supported": false}, {"index": 1, "supported": true}]}'
        ),
        min_survival_ratio=0.6,
    )
    draft = "Orange alert is issued in Thrissur [1]. Heavy rain is expected [1]."
    res = await verifier.verify(draft, sources)
    assert res.refused


@pytest.mark.anyio
async def test_verifier_allows_112_and_handles_invalid_json_gracefully() -> None:
    sources = [_src("Red alert issued in Thrissur.")]
    verifier = VerifierAgent(FakeLLM("not json"))
    draft = "A red alert is active in Thrissur; call 112 in an emergency [1]."
    res = await verifier.verify(draft, sources)
    assert not res.refused
    assert not res.used_llm
    assert res.cited == [1]


@pytest.mark.anyio
async def test_verifier_catches_hallucinated_malayalam_alert_colour() -> None:
    sources = [_src("Yellow alert issued for Thrissur.")]
    verifier = VerifierAgent(FakeLLM('{"verdicts": [{"index": 0, "supported": true}]}'))
    draft = "തൃശ്ശൂരിൽ ഇന്ന് റെഡ് അലർട്ട് പ്രഖ്യാപിച്ചിട്ടുണ്ട് [1]."
    res = await verifier.verify(draft, sources)
    assert res.refused
