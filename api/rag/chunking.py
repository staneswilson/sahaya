"""Split sections into overlapping, sentence-aligned chunks measured in model tokens."""

import math
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from functools import lru_cache

from api.rag.extract import Section

TokenCounter = Callable[[str], int]

# Sentence ends: Latin punctuation, the danda (used in some Malayalam text), newlines.
_SENTENCE_END = re.compile(r"(?<=[.!?।])\s+|\n+")


@dataclass
class TextChunk:
    text: str
    section: str | None
    index: int


@lru_cache(maxsize=1)
def _bge_tokenizer():  # pragma: no cover - needs network on first use
    from tokenizers import Tokenizer

    return Tokenizer.from_pretrained("BAAI/bge-m3")


def bge_token_count(text: str) -> int:
    """Token count under the BGE-M3 (XLM-R) tokenizer, the model we embed with."""
    return len(_bge_tokenizer().encode(text, add_special_tokens=False).ids)


def approx_token_count(text: str) -> int:
    """Offline estimate: ~1.3 tokens per English word; Malayalam words split more."""
    total = 0.0
    for word in text.split():
        if any("ഀ" <= c <= "ൿ" for c in word):
            total += max(1, math.ceil(len(word) / 3))
        else:
            total += 1.3
    return math.ceil(total)


def default_token_counter() -> TokenCounter:
    try:
        _bge_tokenizer()
    except Exception:
        return approx_token_count
    return bge_token_count


def split_sentences(text: str) -> list[str]:
    return [s.strip() for s in _SENTENCE_END.split(text) if s and s.strip()]


def _split_long(sentence: str, max_tokens: int, count: TokenCounter) -> list[str]:
    """Break a sentence that alone exceeds max_tokens at word boundaries."""
    pieces: list[str] = []
    words: list[str] = []
    for word in sentence.split():
        if words and count(" ".join([*words, word])) > max_tokens:
            pieces.append(" ".join(words))
            words = []
        words.append(word)
    if words:
        pieces.append(" ".join(words))
    return pieces


def chunk_sections(
    sections: Iterable[Section],
    *,
    max_tokens: int = 450,
    overlap_tokens: int = 50,
    count_tokens: TokenCounter = approx_token_count,
) -> list[TextChunk]:
    """Pack whole sentences into chunks of at most `max_tokens`.

    Each new chunk starts with the trailing sentences of the previous chunk
    (up to `overlap_tokens`), so a fact that straddles a boundary is still
    retrievable. Chunks never cross a section boundary, which keeps the
    section metadata accurate.
    """
    if overlap_tokens >= max_tokens:
        raise ValueError("overlap_tokens must be smaller than max_tokens")

    chunks: list[TextChunk] = []
    for section in sections:
        sentences: list[tuple[str, int]] = []
        for s in split_sentences(section.text):
            parts = (
                [s] if count_tokens(s) <= max_tokens else _split_long(s, max_tokens, count_tokens)
            )
            sentences.extend((p, count_tokens(p)) for p in parts)

        current: list[tuple[str, int]] = []
        size = 0
        for sentence, n in sentences:
            if current and size + n > max_tokens:
                chunks.append(_make_chunk(current, section.title, len(chunks)))
                current, size = _tail(current, overlap_tokens)
                if size + n > max_tokens:  # overlap + this sentence would not fit
                    current, size = [], 0
            current.append((sentence, n))
            size += n
        if current:
            chunks.append(_make_chunk(current, section.title, len(chunks)))
    return chunks


def _tail(sentences: list[tuple[str, int]], budget: int) -> tuple[list[tuple[str, int]], int]:
    kept: list[tuple[str, int]] = []
    size = 0
    for sentence, n in reversed(sentences):
        if size + n > budget:
            break
        kept.insert(0, (sentence, n))
        size += n
    return kept, size


def _make_chunk(sentences: list[tuple[str, int]], section: str | None, index: int) -> TextChunk:
    return TextChunk(text=" ".join(s for s, _ in sentences), section=section, index=index)
