"""Turn a downloaded PDF / HTML / text file into titled sections of plain text."""

import re
from dataclasses import dataclass
from pathlib import Path

from bs4 import BeautifulSoup
from pypdf import PdfReader


@dataclass
class Section:
    title: str | None
    text: str


# "3.2 Flood Forecasting", "CHAPTER 4", "4. Do's and Don'ts"
_NUMBERED_HEADING = re.compile(r"^(chapter\s+\d+|\d+(\.\d+){0,3}\.?)\s+\S.{2,80}$", re.IGNORECASE)
_PAGE_NUMBER = re.compile(r"^\s*(page\s*)?\d+(\s*(of|/)\s*\d+)?\s*$", re.IGNORECASE)


def _looks_like_heading(line: str) -> bool:
    if len(line) > 90 or (line.endswith((".", ",", ";", ":")) and not line.isupper()):
        return False
    if _NUMBERED_HEADING.match(line):
        return True
    letters = [c for c in line if c.isalpha()]
    # Short ALL-CAPS lines in English PDFs are almost always headings.
    return len(letters) >= 3 and line.isupper() and len(line.split()) <= 10


def split_into_sections(lines: list[str]) -> list[Section]:
    sections: list[Section] = []
    title: str | None = None
    buf: list[str] = []

    def flush() -> None:
        text = normalise_whitespace(" ".join(buf))
        if text:
            sections.append(Section(title=title, text=text))
        buf.clear()

    for raw in lines:
        line = raw.strip()
        if not line or _PAGE_NUMBER.match(line):
            continue
        if _looks_like_heading(line):
            flush()
            title = normalise_whitespace(line)
        else:
            buf.append(line)
    flush()
    return sections


def normalise_whitespace(text: str) -> str:
    text = text.replace("­", "")  # soft hyphen
    text = re.sub(r"(\w)-\s+(\w)", r"\1\2", text)  # words broken across lines
    return re.sub(r"\s+", " ", text).strip()


def extract_pdf(path: Path) -> list[Section]:
    reader = PdfReader(path)
    lines: list[str] = []
    for page in reader.pages:
        lines.extend((page.extract_text() or "").splitlines())
    return split_into_sections(lines)


def extract_html(html: str) -> list[Section]:
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "nav", "header", "footer", "noscript", "form"]):
        tag.decompose()
    root = soup.find("main") or soup.find("article") or soup.body or soup

    sections: list[Section] = []
    title: str | None = None
    buf: list[str] = []
    for el in root.find_all(["h1", "h2", "h3", "h4", "p", "li", "td"]):
        text = normalise_whitespace(el.get_text(" "))
        if not text:
            continue
        if el.name in {"h1", "h2", "h3", "h4"}:
            if buf:
                sections.append(Section(title=title, text=" ".join(buf)))
                buf = []
            title = text
        else:
            buf.append(text)
    if buf:
        sections.append(Section(title=title, text=" ".join(buf)))
    return sections


def extract(path: Path) -> list[Section]:
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        return extract_pdf(path)
    if suffix in {".html", ".htm"}:
        return extract_html(path.read_text(encoding="utf-8", errors="replace"))
    if suffix in {".txt", ".md"}:
        return split_into_sections(path.read_text(encoding="utf-8").splitlines())
    raise ValueError(f"unsupported file type: {path.name}")
