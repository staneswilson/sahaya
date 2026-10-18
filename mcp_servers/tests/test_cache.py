import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from mcp_servers.common.cache import CacheUnavailable, LiveCache
from mcp_servers.common.kerala import normalise_district

FETCHED = datetime(2026, 7, 1, 6, 0, tzinfo=UTC)


def write_feed(directory: Path, name: str, fetched_at: str = FETCHED.isoformat()) -> None:
    (directory / f"{name}.json").write_text(
        json.dumps(
            {
                "source": {"name": "Test feed", "url": "https://example.gov.in/feed"},
                "fetched_at": fetched_at,
                "records": [{"x": 1}],
            }
        ),
        encoding="utf-8",
    )


def test_fresh_and_stale(tmp_path: Path) -> None:
    write_feed(tmp_path, "alerts")
    feed = LiveCache(tmp_path).load("alerts")

    fresh = feed.freshness(FETCHED + timedelta(hours=2))
    assert fresh["stale"] is False and fresh["age_hours"] == 2.0

    stale = feed.freshness(FETCHED + timedelta(hours=6, minutes=1))
    assert stale["stale"] is True
    assert "may be out of date" in stale["freshness_note"]


def test_missing_and_malformed_caches(tmp_path: Path) -> None:
    cache = LiveCache(tmp_path)
    with pytest.raises(CacheUnavailable):
        cache.load("alerts")
    write_feed(tmp_path, "naive", fetched_at="2026-07-01T06:00:00")
    with pytest.raises(CacheUnavailable, match="timezone"):
        cache.load("naive")


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("Thrissur", "Thrissur"),
        ("trichur", "Thrissur"),
        ("Calicut district", "Kozhikode"),
        ("തൃശ്ശൂർ", "Thrissur"),
        ("Chennai", None),
    ],
)
def test_normalise_district(name: str, expected: str | None) -> None:
    assert normalise_district(name) == expected
