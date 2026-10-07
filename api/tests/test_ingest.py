from pathlib import Path

import pytest

from api.rag.ingest import build_records
from api.rag.manifest import SourceDocument


def word_count(text: str) -> int:
    return len(text.split())


@pytest.fixture
def doc() -> SourceDocument:
    return SourceDocument(
        id="ndma-floods-dos-donts",
        title="Floods: Do's and Don'ts",
        publisher="NDMA",
        lang="en",
        url="https://example.gov.in/floods.html",
        hazards=("flood",),
    )


def test_build_records_keeps_citation_metadata(tmp_path: Path, doc: SourceDocument) -> None:
    page = tmp_path / "ndma-floods-dos-donts.html"
    page.write_text(
        "<main><h2>Before a flood</h2><p>Keep an emergency kit ready.</p></main>",
        encoding="utf-8",
    )
    meta = {"source_url": doc.url, "retrieved_at": "2026-07-01T10:00:00+00:00"}

    (record,) = build_records(doc, page, meta, word_count)

    assert record.text == "Keep an emergency kit ready."
    assert record.section == "Before a flood"
    assert record.source_url == doc.url
    assert record.lang == "en"
    assert record.hazards == ["flood"]
    assert record.retrieved_at is not None and record.retrieved_at.year == 2026


def test_build_records_refuses_documents_without_a_source(tmp_path: Path) -> None:
    doc = SourceDocument(id="x", title="t", publisher="NDMA", lang="en")
    page = tmp_path / "x.txt"
    page.write_text("Some text.", encoding="utf-8")
    with pytest.raises(ValueError, match="cannot cite"):
        build_records(doc, page, {}, word_count)
