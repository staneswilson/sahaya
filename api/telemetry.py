"""Anonymized query logging and live-alert reading for the volunteer GraphQL dashboard."""

import json
import os
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Protocol

from psycopg_pool import AsyncConnectionPool

from api.kerala import normalise_district
from api.lang import Lang

_PHONE_RE = re.compile(r"\+?\d[\d\s\-]{7,}\d")
_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_STALE_AFTER = timedelta(hours=6)


def sanitise_question(question: str) -> str:
    """Strip any accidental phone numbers or emails before storing in query_logs."""
    cleaned = _PHONE_RE.sub("[redacted]", question)
    cleaned = _EMAIL_RE.sub("[redacted]", cleaned)
    return " ".join(cleaned.strip().split())[:300]


@dataclass
class DistrictAlertRow:
    district: str
    level: str
    hazard: str | None
    valid_for: str | None
    issued_at: str | None
    source_url: str
    fetched_at: str | None
    stale: bool


@dataclass
class QuestionCountRow:
    question: str
    lang: str
    count: int


@dataclass
class FeedHealthRow:
    alerts_available: bool
    alerts_fetched_at: str | None
    alerts_stale: bool
    river_levels_available: bool
    river_levels_fetched_at: str | None
    river_levels_stale: bool
    relief_camps_available: bool
    relief_camps_fetched_at: str | None
    relief_camps_stale: bool
    total_queries: int
    total_refusals: int


class DashboardStore(Protocol):
    async def top_questions(self, limit: int = 10, days: int = 7) -> list[QuestionCountRow]: ...

    async def refused_questions(self, limit: int = 20, days: int = 7) -> list[QuestionCountRow]: ...

    async def current_alerts(self, district: str | None = None) -> list[DistrictAlertRow]: ...

    async def feed_health(self) -> FeedHealthRow: ...


def _read_live_feed_json(
    feed_name: str, live_dir: Path | None = None, s3_uri: str | None = None
) -> dict[str, Any] | None:
    if s3_uri and s3_uri.startswith("s3://"):
        import boto3

        bucket, _, prefix = s3_uri.removeprefix("s3://").partition("/")
        prefix = prefix.strip("/")
        key = f"{prefix}/{feed_name}.json" if prefix else f"{feed_name}.json"
        try:
            obj = boto3.client("s3").get_object(Bucket=bucket, Key=key)
            return json.loads(obj["Body"].read().decode("utf-8"))
        except Exception:
            return None

    directory = live_dir or Path(os.environ.get("LIVE_DATA_DIR", "data/live"))
    path = directory / f"{feed_name}.json"
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def _feed_freshness(
    raw: dict[str, Any] | None, *, now: datetime | None = None
) -> tuple[bool, str | None, bool]:
    if not raw:
        return False, None, False
    now_dt = now or datetime.now(UTC)
    fetched_raw = raw.get("fetched_at")
    stale = False
    if isinstance(fetched_raw, str):
        try:
            dt = datetime.fromisoformat(fetched_raw)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=UTC)
            stale = (now_dt - dt) > _STALE_AFTER
        except ValueError:
            stale = True
    return True, fetched_raw if isinstance(fetched_raw, str) else None, stale


def parse_alerts_payload(
    raw: dict[str, Any] | None, *, district: str | None = None, now: datetime | None = None
) -> tuple[list[DistrictAlertRow], str | None, bool]:
    if not raw:
        return [], None, False
    now_dt = now or datetime.now(UTC)
    fetched_raw = raw.get("fetched_at")
    stale = False
    if isinstance(fetched_raw, str):
        try:
            dt = datetime.fromisoformat(fetched_raw)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=UTC)
            stale = (now_dt - dt) > _STALE_AFTER
        except ValueError:
            stale = True

    wanted = normalise_district(district) if district else None
    source_url = str((raw.get("source") or {}).get("url") or "")
    rows: list[DistrictAlertRow] = []
    for rec in raw.get("records") or []:
        dist = normalise_district(str(rec.get("district") or ""))
        lvl = str(rec.get("level") or "").lower()
        if not dist or lvl not in ("green", "yellow", "orange", "red"):
            continue
        if wanted and dist != wanted:
            continue
        rows.append(
            DistrictAlertRow(
                district=dist,
                level=lvl,
                hazard=rec.get("hazard"),
                valid_for=rec.get("valid_for"),
                issued_at=rec.get("issued_at"),
                source_url=str(rec.get("source_url") or source_url),
                fetched_at=fetched_raw,
                stale=stale,
            )
        )
    return rows, fetched_raw, stale


@dataclass
class _LoggedEntry:
    question_norm: str
    lang: str
    refused: bool
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))


class InMemoryTelemetry:
    """In-memory query logger & dashboard store for unit tests and fake-DB runs."""

    def __init__(
        self,
        *,
        live_dir: Path | None = None,
        alerts_payload: dict[str, Any] | None = None,
    ) -> None:
        self.entries: list[_LoggedEntry] = []
        self._live_dir = live_dir
        self._alerts_payload = alerts_payload

    async def log(
        self,
        *,
        question: str,
        lang: Lang,
        intent: str,
        district: str | None,
        refused: bool,
        tools_used: list[str],
        latency_ms: int,
    ) -> None:
        self.entries.append(
            _LoggedEntry(question_norm=sanitise_question(question), lang=lang, refused=refused)
        )

    async def top_questions(self, limit: int = 10, days: int = 7) -> list[QuestionCountRow]:
        return self._aggregate(refused=None, limit=limit, days=days)

    async def refused_questions(self, limit: int = 20, days: int = 7) -> list[QuestionCountRow]:
        return self._aggregate(refused=True, limit=limit, days=days)

    def _aggregate(self, *, refused: bool | None, limit: int, days: int) -> list[QuestionCountRow]:
        cutoff = datetime.now(UTC) - timedelta(days=days)
        counts: dict[tuple[str, str], int] = {}
        for e in self.entries:
            if e.created_at < cutoff:
                continue
            if refused is not None and e.refused != refused:
                continue
            key = (e.question_norm, e.lang)
            counts[key] = counts.get(key, 0) + 1
        ordered = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0][0]))[:limit]
        return [QuestionCountRow(question=q, lang=lang, count=n) for (q, lang), n in ordered]

    async def current_alerts(self, district: str | None = None) -> list[DistrictAlertRow]:
        raw = self._alerts_payload or _read_live_feed_json("alerts", live_dir=self._live_dir)
        rows, _, _ = parse_alerts_payload(raw, district=district)
        return rows

    async def feed_health(self) -> FeedHealthRow:
        alerts_raw = self._alerts_payload or _read_live_feed_json("alerts", live_dir=self._live_dir)
        rivers_raw = _read_live_feed_json("river_levels", live_dir=self._live_dir)
        camps_raw = _read_live_feed_json("relief_camps", live_dir=self._live_dir)
        a_ok, a_at, a_stale = _feed_freshness(alerts_raw)
        r_ok, r_at, r_stale = _feed_freshness(rivers_raw)
        c_ok, c_at, c_stale = _feed_freshness(camps_raw)
        return FeedHealthRow(
            alerts_available=a_ok,
            alerts_fetched_at=a_at,
            alerts_stale=a_stale,
            river_levels_available=r_ok,
            river_levels_fetched_at=r_at,
            river_levels_stale=r_stale,
            relief_camps_available=c_ok,
            relief_camps_fetched_at=c_at,
            relief_camps_stale=c_stale,
            total_queries=len(self.entries),
            total_refusals=sum(1 for e in self.entries if e.refused),
        )


class PgTelemetry:
    """Postgres-backed anonymized query telemetry + live alert dashboard queries."""

    def __init__(
        self,
        pool: AsyncConnectionPool,
        *,
        live_dir: Path | None = None,
        live_s3_uri: str | None = None,
        live_backend: str | None = None,
    ) -> None:
        self._pool = pool
        self._live_dir = live_dir
        self._live_s3_uri = live_s3_uri
        self._live_backend = live_backend

    async def _feed(self, name: str) -> dict[str, Any] | None:
        if self._live_backend == "postgres":
            async with self._pool.connection() as conn:
                cur = await conn.execute("SELECT payload FROM live_feeds WHERE name = %s", (name,))
                row = await cur.fetchone()
            return row[0] if row else None
        return _read_live_feed_json(name, live_dir=self._live_dir, s3_uri=self._live_s3_uri)

    async def log(
        self,
        *,
        question: str,
        lang: Lang,
        intent: str,
        district: str | None,
        refused: bool,
        tools_used: list[str],
        latency_ms: int,
    ) -> None:
        async with self._pool.connection() as conn:
            await conn.execute(
                """
                INSERT INTO query_logs
                    (question_norm, lang, intent, district, refused, tools_used, latency_ms)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    sanitise_question(question),
                    lang,
                    intent,
                    district,
                    refused,
                    tools_used,
                    latency_ms,
                ),
            )

    async def top_questions(self, limit: int = 10, days: int = 7) -> list[QuestionCountRow]:
        async with self._pool.connection() as conn:
            cur = await conn.execute(
                """
                SELECT question_norm, lang, count(*)::int AS cnt
                FROM query_logs
                WHERE created_at >= now() - make_interval(days => %s)
                GROUP BY question_norm, lang
                ORDER BY cnt DESC, question_norm ASC
                LIMIT %s
                """,
                (days, limit),
            )
            return [
                QuestionCountRow(question=r[0], lang=r[1], count=r[2]) for r in await cur.fetchall()
            ]

    async def refused_questions(self, limit: int = 20, days: int = 7) -> list[QuestionCountRow]:
        async with self._pool.connection() as conn:
            cur = await conn.execute(
                """
                SELECT question_norm, lang, count(*)::int AS cnt
                FROM query_logs
                WHERE refused = true
                  AND created_at >= now() - make_interval(days => %s)
                GROUP BY question_norm, lang
                ORDER BY cnt DESC, question_norm ASC
                LIMIT %s
                """,
                (days, limit),
            )
            return [
                QuestionCountRow(question=r[0], lang=r[1], count=r[2]) for r in await cur.fetchall()
            ]

    async def current_alerts(self, district: str | None = None) -> list[DistrictAlertRow]:
        raw = await self._feed("alerts")
        rows, _, _ = parse_alerts_payload(raw, district=district)
        return rows

    async def feed_health(self) -> FeedHealthRow:
        alerts_raw = await self._feed("alerts")
        rivers_raw = await self._feed("river_levels")
        camps_raw = await self._feed("relief_camps")
        a_ok, a_at, a_stale = _feed_freshness(alerts_raw)
        r_ok, r_at, r_stale = _feed_freshness(rivers_raw)
        c_ok, c_at, c_stale = _feed_freshness(camps_raw)
        async with self._pool.connection() as conn:
            cur = await conn.execute(
                "SELECT count(*)::int, coalesce(sum(CASE WHEN refused THEN 1 ELSE 0 END), 0)::int "
                "FROM query_logs"
            )
            total, refused = await cur.fetchone()
        return FeedHealthRow(
            alerts_available=a_ok,
            alerts_fetched_at=a_at,
            alerts_stale=a_stale,
            river_levels_available=r_ok,
            river_levels_fetched_at=r_at,
            river_levels_stale=r_stale,
            relief_camps_available=c_ok,
            relief_camps_fetched_at=c_at,
            relief_camps_stale=c_stale,
            total_queries=total,
            total_refusals=refused,
        )
