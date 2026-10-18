"""Read-only access to the live-data caches written by the fetchers.

Tools never fetch the web themselves and never invent values: they read the
latest cached copy of an official feed, and every answer they give carries
when that copy was fetched and whether it is stale (older than 6 hours).

Cache file format (data/live/<name>.json):
    {
      "source": {"name": "...", "url": "https://..."},
      "fetched_at": "2026-07-01T06:30:00+05:30",
      "records": [ {...}, ... ]
    }
"""

import json
import os
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

STALE_AFTER = timedelta(hours=6)


@dataclass
class CachedFeed:
    name: str
    source_name: str
    source_url: str
    fetched_at: datetime
    records: list[dict[str, Any]]

    def freshness(self, now: datetime) -> dict[str, Any]:
        age = now - self.fetched_at
        hours = round(age.total_seconds() / 3600, 1)
        stale = age > STALE_AFTER
        note = (
            f"This data was fetched {hours} hours ago and may be out of date. "
            f"Check {self.source_url} for the latest."
            if stale
            else f"Fetched {hours} hours ago from {self.source_name}."
        )
        return {
            "fetched_at": self.fetched_at.isoformat(),
            "age_hours": hours,
            "stale": stale,
            "freshness_note": note,
        }


class CacheUnavailable(Exception):
    pass


class LiveCache:
    def __init__(self, directory: Path, now: Callable[[], datetime] | None = None) -> None:
        self.directory = directory
        self.now = now or (lambda: datetime.now(UTC))

    @classmethod
    def from_env(cls) -> "LiveCache":
        return cls(Path(os.environ.get("LIVE_DATA_DIR", "data/live")))

    def load(self, name: str) -> CachedFeed:
        path = self.directory / f"{name}.json"
        if not path.exists():
            raise CacheUnavailable(f"no cached {name} data")
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            fetched_at = datetime.fromisoformat(raw["fetched_at"])
            if fetched_at.tzinfo is None:
                raise ValueError("fetched_at must include a timezone")
            return CachedFeed(
                name=name,
                source_name=raw["source"]["name"],
                source_url=raw["source"]["url"],
                fetched_at=fetched_at,
                records=list(raw["records"]),
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise CacheUnavailable(f"cached {name} data is malformed: {exc}") from exc


def unavailable(what: str, official_url: str) -> dict[str, Any]:
    return {
        "available": False,
        "message": (
            f"Live {what} data is not available right now, so I cannot report it. "
            f"Check {official_url} or call 112 in an emergency."
        ),
        "source_url": official_url,
    }
