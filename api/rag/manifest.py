"""The document manifest: which official documents we ingest and where they came from."""

import tomllib
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

LANGS = {"en", "ml"}


@dataclass(frozen=True)
class SourceDocument:
    id: str
    title: str
    publisher: str
    lang: str
    url: str = ""
    published_date: date | None = None
    hazards: tuple[str, ...] = field(default_factory=tuple)
    notes: str = ""

    def raw_path(self, raw_dir: Path) -> Path | None:
        """The downloaded file for this document, whatever its extension."""
        matches = sorted(p for p in raw_dir.glob(f"{self.id}.*") if p.suffix != ".json")
        return matches[0] if matches else None


def load_manifest(path: Path) -> list[SourceDocument]:
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    docs: list[SourceDocument] = []
    seen: set[str] = set()
    for entry in data.get("document", []):
        doc = SourceDocument(
            id=entry["id"],
            title=entry["title"],
            publisher=entry["publisher"],
            lang=entry["lang"],
            url=entry.get("url", ""),
            published_date=entry.get("published_date"),
            hazards=tuple(entry.get("hazards", [])),
            notes=entry.get("notes", ""),
        )
        if doc.lang not in LANGS:
            raise ValueError(f"{doc.id}: lang must be one of {sorted(LANGS)}, got {doc.lang!r}")
        if doc.id in seen:
            raise ValueError(f"duplicate document id {doc.id!r}")
        seen.add(doc.id)
        docs.append(doc)
    return docs
