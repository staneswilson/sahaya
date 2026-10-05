"""Download manifest documents into data/raw/, politely.

Usage: python -m api.rag.download [--manifest data/manifest.toml] [--raw-dir data/raw]

Each file is saved as <id>.<ext> with a sidecar <id>.meta.json recording the
source URL, final URL and retrieval time, so every chunk can cite where and
when its text came from. Already-downloaded documents are skipped.
"""

import argparse
import json
import time
from datetime import UTC, datetime
from pathlib import Path

import httpx

from api.rag.manifest import SourceDocument, load_manifest

USER_AGENT = "sahaya-ingest/0.1 (open-source disaster information assistant)"
DELAY_SECONDS = 3.0

_CONTENT_TYPES = {
    "application/pdf": ".pdf",
    "text/html": ".html",
    "text/plain": ".txt",
}


def meta_path(raw_dir: Path, doc_id: str) -> Path:
    return raw_dir / f"{doc_id}.meta.json"


def read_meta(raw_dir: Path, doc_id: str) -> dict:
    path = meta_path(raw_dir, doc_id)
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def _extension(response: httpx.Response) -> str:
    content_type = response.headers.get("content-type", "").split(";")[0].strip().lower()
    if content_type in _CONTENT_TYPES:
        return _CONTENT_TYPES[content_type]
    suffix = Path(response.url.path).suffix.lower()
    return suffix if suffix in {".pdf", ".html", ".htm", ".txt"} else ".html"


def download(doc: SourceDocument, raw_dir: Path, client: httpx.Client) -> Path:
    response = client.get(doc.url)
    response.raise_for_status()
    path = raw_dir / f"{doc.id}{_extension(response)}"
    path.write_bytes(response.content)
    meta = {
        "id": doc.id,
        "source_url": doc.url,
        "final_url": str(response.url),
        "retrieved_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "content_type": response.headers.get("content-type", ""),
        "bytes": len(response.content),
    }
    meta_path(raw_dir, doc.id).write_text(json.dumps(meta, indent=2), encoding="utf-8")
    return path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--manifest", type=Path, default=Path("data/manifest.toml"))
    parser.add_argument("--raw-dir", type=Path, default=Path("data/raw"))
    args = parser.parse_args()

    args.raw_dir.mkdir(parents=True, exist_ok=True)
    docs = load_manifest(args.manifest)
    with httpx.Client(
        headers={"User-Agent": USER_AGENT}, follow_redirects=True, timeout=60
    ) as client:
        for doc in docs:
            if doc.raw_path(args.raw_dir):
                print(f"skip  {doc.id} (already downloaded)")
                continue
            if not doc.url:
                print(f"skip  {doc.id} (no url in manifest)")
                continue
            try:
                path = download(doc, args.raw_dir, client)
                print(f"saved {path}")
            except httpx.HTTPError as exc:
                print(f"FAIL  {doc.id}: {exc}")
            time.sleep(DELAY_SECONDS)


if __name__ == "__main__":
    main()
