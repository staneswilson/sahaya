import pytest

from api.agents.answer import AnswerService
from api.tests.fakes import FakeLLM, FakeRetriever, chunk
from api.translate import translate_preserving_citations


class TaggingTranslator:
    """Marks each sentence so the test can see what was sent for translation."""

    def __init__(self) -> None:
        self.seen: list[str] = []

    def translate(self, sentences: list[str]) -> list[str]:
        self.seen.extend(sentences)
        return [f"ML({s})" for s in sentences]


def test_citations_are_not_sent_to_the_translator_and_are_reattached() -> None:
    translator = TaggingTranslator()
    text = "- Move to higher ground [1].\n- Switch off power. [2][3]"
    out = translate_preserving_citations(text, translator)
    assert translator.seen == ["Move to higher ground", "Switch off power."]
    assert out == "- ML(Move to higher ground) [1].\n- ML(Switch off power.) [2][3]"


@pytest.mark.anyio
async def test_translate_strategy_generates_english_then_translates() -> None:
    llm = FakeLLM("Move to higher ground [1].")
    translator = TaggingTranslator()
    service = AnswerService(
        FakeRetriever([chunk(1, "Move to higher ground.")]),
        llm,
        strategy="translate",
        translator=translator,
    )
    result = await service.answer("വെള്ളം കയറിയാൽ എന്ത് ചെയ്യണം?")

    assert "Write the answer in English." in llm.calls[0][0][0].content
    assert result.lang == "ml"
    assert result.answer == "ML(Move to higher ground) [1]."
    assert "translate" in result.timings_ms


def test_translate_strategy_requires_a_translator() -> None:
    with pytest.raises(ValueError):
        AnswerService(FakeRetriever([]), FakeLLM(), strategy="translate")
