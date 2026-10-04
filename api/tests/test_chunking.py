import itertools

from api.rag.chunking import approx_token_count, chunk_sections, split_sentences
from api.rag.extract import Section, extract_html, split_into_sections


def word_count(text: str) -> int:
    return len(text.split())


def test_split_sentences_handles_latin_and_newlines() -> None:
    text = "Move to higher ground. Switch off power!\nKeep an emergency kit?"
    assert split_sentences(text) == [
        "Move to higher ground.",
        "Switch off power!",
        "Keep an emergency kit?",
    ]


def test_chunks_respect_max_tokens_and_overlap() -> None:
    sentences = [f"Sentence number {i} has five words." for i in range(40)]
    section = Section(title="Before a flood", text=" ".join(sentences))

    chunks = chunk_sections([section], max_tokens=30, overlap_tokens=10, count_tokens=word_count)

    assert len(chunks) > 1
    assert all(word_count(c.text) <= 30 for c in chunks)
    assert all(c.section == "Before a flood" for c in chunks)
    # The last sentence of each chunk opens the next one.
    for prev, nxt in itertools.pairwise(chunks):
        last_sentence = split_sentences(prev.text)[-1]
        assert nxt.text.startswith(last_sentence)
    assert [c.index for c in chunks] == list(range(len(chunks)))


def test_chunks_do_not_cross_sections() -> None:
    sections = [Section("A", "One. Two."), Section("B", "Three. Four.")]
    chunks = chunk_sections(sections, max_tokens=100, overlap_tokens=10, count_tokens=word_count)
    assert [(c.section, c.text) for c in chunks] == [("A", "One. Two."), ("B", "Three. Four.")]


def test_overlong_sentence_is_split_on_words() -> None:
    section = Section(None, " ".join(["word"] * 25))
    chunks = chunk_sections([section], max_tokens=10, overlap_tokens=2, count_tokens=word_count)
    assert all(word_count(c.text) <= 10 for c in chunks)
    assert sum(word_count(c.text) for c in chunks) >= 25


def test_approx_token_count_counts_malayalam_higher() -> None:
    assert approx_token_count("water level") == 3
    assert approx_token_count("വെള്ളപ്പൊക്കം") > 1


def test_pdf_lines_become_sections() -> None:
    lines = [
        "1. INTRODUCTION",
        "Floods are the most frequent disaster.",
        "12",
        "2.1 Do's Before a Flood",
        "Keep an emergency kit ready.",
    ]
    sections = split_into_sections(lines)
    assert [s.title for s in sections] == ["1. INTRODUCTION", "2.1 Do's Before a Flood"]
    assert sections[1].text == "Keep an emergency kit ready."


def test_html_headings_become_sections() -> None:
    html = """
    <html><body><nav>Home | About</nav><main>
      <h2>During a flood</h2><p>Move to higher ground.</p><li>Avoid flood water.</li>
      <h2>After a flood</h2><p>Boil drinking water.</p>
    </main><script>track()</script></body></html>
    """
    sections = extract_html(html)
    assert [(s.title, s.text) for s in sections] == [
        ("During a flood", "Move to higher ground. Avoid flood water."),
        ("After a flood", "Boil drinking water."),
    ]
