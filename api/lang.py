"""Language detection for the two pilot languages.

Malayalam has its own Unicode block (U+0D00-U+0D7F), so script counting is
more reliable here than a statistical detector, especially for short voice
transcripts and for Manglish-free questions. Romanised Malayalam
("vellam kayari") is detected as English; that is a known limitation.
"""

from typing import Literal

Lang = Literal["en", "ml"]
SUPPORTED: tuple[Lang, ...] = ("en", "ml")


def detect_language(text: str, *, threshold: float = 0.3) -> Lang:
    letters = [c for c in text if c.isalpha() or "ഀ" <= c <= "ൿ"]
    if not letters:
        return "en"
    malayalam = sum(1 for c in letters if "ഀ" <= c <= "ൿ")
    return "ml" if malayalam / len(letters) >= threshold else "en"
