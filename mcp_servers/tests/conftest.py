from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from mcp_servers.common.cache import LiveCache

FIXTURES = Path(__file__).parent / "fixtures"
IST = timezone(timedelta(hours=5, minutes=30))
FETCHED_AT = datetime(2026, 7, 1, 6, 0, tzinfo=IST)


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
def fresh_cache() -> LiveCache:
    return LiveCache(FIXTURES, now=lambda: FETCHED_AT + timedelta(hours=1))


@pytest.fixture
def stale_cache() -> LiveCache:
    return LiveCache(FIXTURES, now=lambda: FETCHED_AT + timedelta(hours=9))


@pytest.fixture
def empty_cache(tmp_path: Path) -> LiveCache:
    return LiveCache(tmp_path)
