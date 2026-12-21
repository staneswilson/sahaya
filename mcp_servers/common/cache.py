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
        """LIVE_DATA_BACKEND=postgres (Render), LIVE_DATA_S3_URI (AWS), else LIVE_DATA_DIR."""
        if os.environ.get("LIVE_DATA_BACKEND") == "postgres":
            return PostgresLiveCache(os.environ["DATABASE_URL"])
        s3_uri = os.environ.get("LIVE_DATA_S3_URI")
        if s3_uri:
            return S3LiveCache(s3_uri)
        return cls(Path(os.environ.get("LIVE_DATA_DIR", "data/live")))

    def _read(self, name: str) -> str | None:
        path = self.directory / f"{name}.json"
        return path.read_text(encoding="utf-8") if path.exists() else None

    def load(self, name: str) -> CachedFeed:
        try:
            text = self._read(name)
        except Exception as exc:  # storage outage: report unavailable, never crash
            raise CacheUnavailable(f"could not read cached {name} data: {exc}") from exc
        if text is None:
            raise CacheUnavailable(f"no cached {name} data")
        try:
            raw = json.loads(text)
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


class S3LiveCache(LiveCache):
    """Reads <prefix>/<name>.json from S3 (written by the ingestion service)."""

    def __init__(self, uri: str, now: Callable[[], datetime] | None = None, client=None) -> None:
        if not uri.startswith("s3://"):
            raise ValueError("LIVE_DATA_S3_URI must look like s3://bucket/prefix")
        bucket, _, prefix = uri.removeprefix("s3://").partition("/")
        super().__init__(Path(prefix), now)
        self.bucket = bucket
        self.prefix = prefix.strip("/")
        if client is None:
            import boto3

            client = boto3.client("s3")
        self.client = client

    def _read(self, name: str) -> str | None:
        key = f"{self.prefix}/{name}.json" if self.prefix else f"{name}.json"
        try:
            obj = self.client.get_object(Bucket=self.bucket, Key=key)
        except self.client.exceptions.NoSuchKey:
            return None
        return obj["Body"].read().decode("utf-8")


class PostgresLiveCache(LiveCache):
    """Reads the current row of the live_feeds table (written via the API by the ingester)."""

    def __init__(self, database_url: str, now: Callable[[], datetime] | None = None) -> None:
        super().__init__(Path("."), now)
        self.database_url = database_url

    def _read(self, name: str) -> str | None:
        import psycopg

        with psycopg.connect(self.database_url, connect_timeout=10) as conn:
            row = conn.execute(
                "SELECT payload::text FROM live_feeds WHERE name = %s", (name,)
            ).fetchone()
        return row[0] if row else None


def unavailable(what: str, official_url: str) -> dict[str, Any]:
    return {
        "available": False,
        "message": (
            f"Live {what} data is not available right now, so I cannot report it. "
            f"Check {official_url} or call 112 in an emergency."
        ),
        "source_url": official_url,
    }
