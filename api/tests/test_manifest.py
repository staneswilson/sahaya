from pathlib import Path

import pytest

from api.rag.manifest import load_manifest

REPO_MANIFEST = Path(__file__).resolve().parents[2] / "data" / "manifest.toml"


def test_repo_manifest_loads() -> None:
    docs = load_manifest(REPO_MANIFEST)
    assert len(docs) >= 10
    assert {d.lang for d in docs} == {"en", "ml"}
    assert all(d.publisher in {"KSDMA", "IMD", "NDMA", "CWC"} for d in docs)


def test_rejects_unknown_language(tmp_path: Path) -> None:
    manifest = tmp_path / "m.toml"
    manifest.write_text(
        '[[document]]\nid="x"\ntitle="t"\npublisher="NDMA"\nlang="ta"\n', encoding="utf-8"
    )
    with pytest.raises(ValueError, match="lang"):
        load_manifest(manifest)


def test_raw_path_ignores_meta_sidecar(tmp_path: Path) -> None:
    manifest = tmp_path / "m.toml"
    manifest.write_text(
        '[[document]]\nid="doc"\ntitle="t"\npublisher="NDMA"\nlang="en"\n', encoding="utf-8"
    )
    (doc,) = load_manifest(manifest)
    (tmp_path / "doc.meta.json").write_text("{}", encoding="utf-8")
    assert doc.raw_path(tmp_path) is None
    (tmp_path / "doc.pdf").write_bytes(b"%PDF")
    assert doc.raw_path(tmp_path) == tmp_path / "doc.pdf"
