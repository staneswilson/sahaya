import pytest

from api.agents.answer import AnswerService
from api.agents.guard import DISCLAIMER, DISCLAIMERS, REFUSAL, REFUSALS
from api.tests.fakes import FakeLLM, FakeRetriever, chunk

CHUNKS = [chunk(1, "Move to higher ground."), chunk(2, "Switch off electricity.")]


@pytest.mark.anyio
async def test_answer_is_grounded_and_cited() -> None:
    llm = FakeLLM("Move to higher ground [1]. Switch off power [2].")
    service = AnswerService(FakeRetriever(CHUNKS), llm)

    result = await service.answer("What do I do in a flood?")

    assert not result.refused
    assert [c.n for c in result.citations] == [1, 2]
    assert result.citations[0].url == "https://example.gov.in/doc-1"
    assert result.text.endswith(DISCLAIMER)
    assert "[1] Guideline 1: https://example.gov.in/doc-1" in result.text

    messages, _ = llm.calls[0]
    assert messages[0].role == "system" and "ONLY the numbered sources" in messages[0].content
    assert '<source id="1"' in messages[1].content
    assert "QUESTION: What do I do in a flood?" in messages[1].content


@pytest.mark.anyio
async def test_refuses_without_calling_the_llm_when_nothing_is_retrieved() -> None:
    llm = FakeLLM()
    result = await AnswerService(FakeRetriever([]), llm).answer("Who won the cricket?")
    assert result.refused and result.answer == REFUSAL
    assert llm.calls == []


@pytest.mark.anyio
async def test_refuses_when_the_model_says_no_answer() -> None:
    result = await AnswerService(FakeRetriever(CHUNKS), FakeLLM("NO_ANSWER")).answer("?")
    assert result.refused
    assert result.citations == []
    assert result.text.endswith(DISCLAIMER)


@pytest.mark.anyio
async def test_refuses_when_nothing_is_cited() -> None:
    llm = FakeLLM("The camp is at the government school.")
    result = await AnswerService(FakeRetriever(CHUNKS), llm).answer("Where is the camp?")
    assert result.refused


@pytest.mark.anyio
async def test_malayalam_question_gets_malayalam_rules_and_messages() -> None:
    llm = FakeLLM("NO_ANSWER")
    service = AnswerService(FakeRetriever(CHUNKS), llm)
    result = await service.answer("വെള്ളം കയറിയാൽ എന്ത് ചെയ്യണം?")

    assert result.lang == "ml"
    assert result.refused
    assert result.answer == REFUSALS["ml"]
    assert result.disclaimer == DISCLAIMERS["ml"]
    system = llm.calls[0][0][0].content
    assert "Malayalam" in system and "keep the [n]" in system


@pytest.mark.anyio
async def test_explicit_language_overrides_detection() -> None:
    llm = FakeLLM("ഉയർന്ന സ്ഥലത്തേക്ക് മാറുക [1].")
    result = await AnswerService(FakeRetriever(CHUNKS), llm).answer("flood?", lang="ml")
    assert result.lang == "ml" and not result.refused
