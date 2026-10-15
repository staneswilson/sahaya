"""English -> Malayalam translation that keeps [n] citations attached to their sentences.

Used by ANSWER_STRATEGY=translate: generate the answer in English (where the
LLM is strongest and the guard is easiest to read), then translate it with
IndicTrans2. Citations are cut off before translation and re-attached after,
because MT models move or drop bracketed numbers.
"""

import re
from functools import lru_cache
from typing import Protocol

from api.agents.guard import split_sentences

# "... ground [1]." and "... ground. [1]" both end in citations (+ maybe a full stop).
_TRAILING_CITATIONS = re.compile(r"(?P<cites>(?:\s*\[\d+\])+)\s*(?P<punct>[.!?।]?)\s*$")
_BULLET = re.compile(r"^\s*([-*•]|\d+[.)])\s+")


class Translator(Protocol):
    def translate(self, sentences: list[str]) -> list[str]:
        """English sentences in, Malayalam sentences out, same length and order."""
        ...


def translate_preserving_citations(text: str, translator: Translator) -> str:
    # Split into (line prefix, [(sentence body, citation suffix)]).
    lines: list[tuple[str, list[tuple[str, str]]]] = []
    bodies: list[str] = []
    for line in text.splitlines():
        if not line.strip():
            continue
        bullet = _BULLET.match(line)
        prefix = bullet.group(0) if bullet else ""
        parts: list[tuple[str, str]] = []
        for sentence in split_sentences(line[len(prefix) :]):
            match = _TRAILING_CITATIONS.search(sentence)
            suffix = match["cites"].strip() + match["punct"] if match else ""
            body = sentence[: match.start()].strip() if match else sentence
            parts.append((body, suffix))
            bodies.append(body)
        lines.append((prefix, parts))

    translated = iter(translator.translate(bodies) if bodies else [])
    out: list[str] = []
    for prefix, parts in lines:
        sentences = []
        for _, suffix in parts:
            body = next(translated).strip()
            sentences.append(f"{body} {suffix}".strip())
        out.append(prefix + " ".join(sentences))
    return "\n".join(out)


class IndicTrans2Translator:  # pragma: no cover - needs the optional translation extra
    """AI4Bharat IndicTrans2 (en -> mal_Mlym).

    Install with `uv sync --extra translation` plus `uv pip install IndicTransToolkit`
    (kept out of the lockfile because it builds from source and fails on some
    platforms). Check the model licence on Hugging Face before deploying.
    """

    def __init__(
        self,
        model_name: str = "ai4bharat/indictrans2-en-indic-dist-200M",
        device: str = "cpu",
    ) -> None:
        import torch
        from transformers import AutoModelForSeq2SeqLM, AutoTokenizer

        try:
            from IndicTransToolkit.processor import IndicProcessor
        except ImportError:
            from IndicTransToolkit import IndicProcessor

        self._torch = torch
        self._device = device
        self._tokenizer = AutoTokenizer.from_pretrained(model_name, trust_remote_code=True)
        self._model = AutoModelForSeq2SeqLM.from_pretrained(model_name, trust_remote_code=True).to(
            device
        )
        self._model.eval()
        self._processor = IndicProcessor(inference=True)

    def translate(self, sentences: list[str]) -> list[str]:
        batch = self._processor.preprocess_batch(
            sentences, src_lang="eng_Latn", tgt_lang="mal_Mlym"
        )
        inputs = self._tokenizer(batch, truncation=True, padding="longest", return_tensors="pt").to(
            self._device
        )
        with self._torch.no_grad():
            generated = self._model.generate(**inputs, max_length=256, num_beams=5)
        decoded = self._tokenizer.batch_decode(
            generated, skip_special_tokens=True, clean_up_tokenization_spaces=True
        )
        return self._processor.postprocess_batch(decoded, lang="mal_Mlym")


@lru_cache(maxsize=1)
def get_translator() -> Translator:  # pragma: no cover
    return IndicTrans2Translator()
