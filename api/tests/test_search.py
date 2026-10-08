import pytest

from api.rag.search import reciprocal_rank_fusion, to_or_tsquery


def test_rrf_rewards_ids_found_by_both_lists() -> None:
    fused = reciprocal_rank_fusion({"vector": [1, 2, 3], "fulltext": [3, 4, 1]}, k=60, top_n=6)
    ids = [i for i, _, _ in fused]
    assert ids[:2] == [1, 3]  # in both lists
    assert set(ids) == {1, 2, 3, 4}
    assert fused[0][2] == {"vector": 1, "fulltext": 3}


def test_rrf_score_formula() -> None:
    ((item, score, _),) = reciprocal_rank_fusion({"a": [7], "b": [7]}, k=60, top_n=1)
    assert item == 7
    assert score == pytest.approx(2 / 61)


def test_rrf_truncates_and_handles_empty_lists() -> None:
    assert reciprocal_rank_fusion({"a": [], "b": []}) == []
    assert len(reciprocal_rank_fusion({"a": list(range(50))}, top_n=6)) == 6


def test_tsquery_is_sanitised_and_ored() -> None:
    assert to_or_tsquery("Red alert in Thrissur? (today) & 'now'") == (
        "red | alert | in | thrissur | today | now"
    )
    assert to_or_tsquery("?!") is None


def test_tsquery_keeps_malayalam_words_whole() -> None:
    # Vowel signs are combining marks; they must not split the word.
    assert to_or_tsquery("വെള്ളം കയറിയാൽ?") == "വെള്ളം | കയറിയാൽ"
