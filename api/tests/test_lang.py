import pytest

from api.lang import detect_language


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Is there a red alert in Thrissur today?", "en"),
        ("വീട്ടിൽ വെള്ളം കയറിയാൽ എന്ത് ചെയ്യണം?", "ml"),
        ("Thrissur-ൽ ഇന്ന് റെഡ് അലർട്ട് ഉണ്ടോ?", "ml"),  # mixed, mostly Malayalam
        ("KSDMA ഹെൽപ്‌ലൈൻ", "ml"),
        ("1077?", "en"),
        ("", "en"),
    ],
)
def test_detect_language(text: str, expected: str) -> None:
    assert detect_language(text) == expected
