from api.agents.guard import enforce_citations


def test_keeps_cited_sentences_and_drops_uncited() -> None:
    draft = "Move to higher ground [1]. The river is very beautiful. Boil water [2]."
    result = enforce_citations(draft, n_sources=2)
    assert not result.refused
    assert result.text == "Move to higher ground [1]. Boil water [2]."
    assert result.cited == [1, 2]
    assert result.dropped == ["The river is very beautiful."]


def test_citation_after_full_stop_stays_with_its_sentence() -> None:
    result = enforce_citations("Move up. [1] Boil water. [2]", n_sources=2)
    assert result.text == "Move up. [1] Boil water. [2]"


def test_out_of_range_citations_do_not_count() -> None:
    result = enforce_citations("Camp at the school [7]. Avoid the bridge [1][9].", n_sources=3)
    assert result.text == "Avoid the bridge [1]."
    assert result.cited == [1]


def test_no_answer_marker_and_empty_drafts_refuse() -> None:
    assert enforce_citations("NO_ANSWER", n_sources=3).refused
    assert enforce_citations("   ", n_sources=3).refused
    assert enforce_citations("I think it is fine.", n_sources=3).refused


def test_bullets_are_preserved() -> None:
    draft = "- Switch off mains power [1].\n- Pray it stops.\n2. Keep documents dry [2]."
    result = enforce_citations(draft, n_sources=2)
    assert result.text == "- Switch off mains power [1].\n2. Keep documents dry [2]."


def test_malayalam_sentences() -> None:
    draft = "ഉയർന്ന സ്ഥലത്തേക്ക് മാറുക [1]. വൈദ്യുതി ഓഫ് ചെയ്യുക [2]."
    result = enforce_citations(draft, n_sources=2)
    assert result.text == draft
