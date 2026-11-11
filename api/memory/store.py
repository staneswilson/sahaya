"""Opt-in user memory (consent, strict key allowlist, PII filter, 90-day expiry, /forget)."""

import math
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Literal, Protocol

import anyio
import numpy as np
from psycopg_pool import AsyncConnectionPool

from api.kerala import normalise_district
from api.lang import Lang
from api.rag.embeddings import Embedder

MemoryKey = Literal["district", "lang", "household_needs"]
ALLOWED_KEYS: frozenset[str] = frozenset({"district", "lang", "household_needs"})
EXPIRY_DAYS = 90

# PII & disallowed health/identity patterns (docs/safety.md Rule 5).
_PHONE_RE = re.compile(r"(?:\+?\d[\d\s\-]{7,}\d)")
_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_NAME_RE = re.compile(r"\b(?:my\s+name\s+is|i\s+am\s+called|call\s+me)\b", re.IGNORECASE)
_HEALTH_RE = re.compile(
    r"\b(?:diabetes|cancer|asthma|hypertension|heart\s+disease|dialysis|prescription|"
    r"diagnosed|medication|insulin|blood\s+pressure|fever|covid|hiv)\b",
    re.IGNORECASE,
)

# Non-medical household care/mobility phrases permitted under Rule 5.
_HOUSEHOLD_NEED_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (
        re.compile(r"\b(elderly|senior|old\s+parents?|grandparents?|aged)\b", re.I),
        "elderly family member",
    ),
    (
        re.compile(r"\b(infant|baby|babies|newborn|toddler|young\s+children)\b", re.I),
        "young child or infant in household",
    ),
    (
        re.compile(r"\b(wheelchair|mobility\s+aid|disabled|differently\s+abled|bedridden)\b", re.I),
        "household member needing mobility assistance",
    ),
    (
        re.compile(r"\b(pregnant|expecting\s+mother)\b", re.I),
        "pregnant family member",
    ),
]


def contains_pii_or_health(value: str) -> bool:
    return bool(
        _PHONE_RE.search(value)
        or _EMAIL_RE.search(value)
        or _NAME_RE.search(value)
        or _HEALTH_RE.search(value)
    )


def validate_memory_entry(key: str, value: str) -> str:
    """Validate and normalise a memory (key, value); raises ValueError on policy violation."""
    if key not in ALLOWED_KEYS:
        raise ValueError(f"disallowed memory key {key!r}")
    cleaned = " ".join(value.strip().split())
    if not cleaned or len(cleaned) > 120:
        raise ValueError("memory value must be 1..120 characters")
    if contains_pii_or_health(cleaned):
        raise ValueError("refusing to store names, phone numbers, emails, or health details")
    if key == "district":
        norm = normalise_district(cleaned)
        if norm is None:
            raise ValueError(f"{cleaned!r} is not a valid Kerala district")
        return norm
    if key == "lang":
        if cleaned not in ("en", "ml"):
            raise ValueError(f"lang must be 'en' or 'ml', got {cleaned!r}")
        return cleaned
    return cleaned


def extract_household_needs(question: str) -> list[str]:
    return [label for pat, label in _HOUSEHOLD_NEED_PATTERNS if pat.search(question)]


@dataclass
class RecalledMemory:
    consented: bool = False
    should_ask_consent: bool = False
    district: str | None = None
    lang: Lang | None = None
    household_needs: list[str] = field(default_factory=list)

    @property
    def keys(self) -> list[str]:
        present: list[str] = []
        if self.district:
            present.append("district")
        if self.lang:
            present.append("lang")
        if self.household_needs:
            present.append("household_needs")
        return present

    @property
    def summary(self) -> str | None:
        parts: list[str] = []
        if self.district:
            parts.append(f"user is in {self.district}")
        if self.lang:
            parts.append("prefers Malayalam" if self.lang == "ml" else "prefers English")
        if self.household_needs:
            parts.append("household needs: " + "; ".join(self.household_needs))
        return ", ".join(parts) if parts else None


class MemoryStore(Protocol):
    async def set_consent(self, user_id: str, consented: bool) -> None: ...

    async def remember(self, user_id: str, key: MemoryKey, value: str) -> bool: ...

    async def recall(self, user_id: str, query: str) -> RecalledMemory: ...

    async def forget(self, user_id: str) -> int: ...

    async def maybe_capture_from_turn(
        self,
        user_id: str,
        *,
        question: str,
        district: str | None,
        lang: Lang | None,
    ) -> None: ...


class NoMemory:
    """Used when memory is disabled (e.g. Phase 4 ablation System C with memory off)."""

    async def set_consent(self, user_id: str, consented: bool) -> None:
        return None

    async def remember(self, user_id: str, key: MemoryKey, value: str) -> bool:
        return False

    async def recall(self, user_id: str, query: str) -> RecalledMemory:
        return RecalledMemory(consented=False, should_ask_consent=False)

    async def forget(self, user_id: str) -> int:
        return 0

    async def maybe_capture_from_turn(
        self,
        user_id: str,
        *,
        question: str,
        district: str | None,
        lang: Lang | None,
    ) -> None:
        return None


@dataclass
class _InMemRow:
    key: MemoryKey
    value: str
    embedding: list[float]
    updated_at: datetime
    expires_at: datetime


def _cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=False))
    na = math.sqrt(sum(x * x for x in a)) or 1.0
    nb = math.sqrt(sum(y * y for y in b)) or 1.0
    return dot / (na * nb)


class InMemoryUserMemory:
    """In-memory implementation enforcing the exact same consent, TTL, and isolation rules."""

    def __init__(self, embedder: Embedder, *, now: Callable[[], datetime] | None = None) -> None:
        self._embedder = embedder
        self._now = now or (lambda: datetime.now(UTC))
        self._consent: dict[str, bool] = {}
        self._rows: dict[str, list[_InMemRow]] = {}

    async def set_consent(self, user_id: str, consented: bool) -> None:
        self._consent[user_id] = consented
        if not consented:
            self._rows.pop(user_id, None)

    async def remember(self, user_id: str, key: MemoryKey, value: str) -> bool:
        if not self._consent.get(user_id, False):
            return False
        clean = validate_memory_entry(key, value)
        (vec,) = self._embedder.embed([f"{key}: {clean}"])
        now = self._now()
        expires = now + timedelta(days=EXPIRY_DAYS)
        rows = self._rows.setdefault(user_id, [])
        if key in ("district", "lang"):
            rows[:] = [r for r in rows if r.key != key]
        else:
            rows[:] = [r for r in rows if not (r.key == key and r.value == clean)]
        rows.append(
            _InMemRow(key=key, value=clean, embedding=vec, updated_at=now, expires_at=expires)
        )
        return True

    async def recall(self, user_id: str, query: str) -> RecalledMemory:
        if user_id not in self._consent:
            return RecalledMemory(consented=False, should_ask_consent=True)
        if not self._consent[user_id]:
            return RecalledMemory(consented=False, should_ask_consent=False)

        now = self._now()
        active = [r for r in self._rows.get(user_id, []) if r.expires_at > now]
        for r in active:
            r.updated_at = now
            r.expires_at = now + timedelta(days=EXPIRY_DAYS)
        self._rows[user_id] = active

        district = next((r.value for r in active if r.key == "district"), None)
        lang_val = next((r.value for r in active if r.key == "lang"), None)
        needs_rows = [r for r in active if r.key == "household_needs"]
        needs: list[str] = []
        if needs_rows:
            (qvec,) = self._embedder.embed([query])
            ranked = sorted(needs_rows, key=lambda r: _cosine(qvec, r.embedding), reverse=True)
            needs = [r.value for r in ranked[:3]]
        return RecalledMemory(
            consented=True,
            should_ask_consent=False,
            district=district,
            lang=lang_val,  # type: ignore[arg-type]
            household_needs=needs,
        )

    async def forget(self, user_id: str) -> int:
        deleted = len(self._rows.pop(user_id, []))
        self._consent.pop(user_id, None)
        return deleted

    async def maybe_capture_from_turn(
        self,
        user_id: str,
        *,
        question: str,
        district: str | None,
        lang: Lang | None,
    ) -> None:
        if not self._consent.get(user_id, False):
            return
        if district:
            await self.remember(user_id, "district", district)
        if lang:
            await self.remember(user_id, "lang", lang)
        for need in extract_household_needs(question):
            await self.remember(user_id, "household_needs", need)


class PgMemoryStore:
    """Postgres + pgvector backed opt-in user memory."""

    def __init__(self, pool: AsyncConnectionPool, embedder: Embedder) -> None:
        self._pool = pool
        self._embedder = embedder

    async def set_consent(self, user_id: str, consented: bool) -> None:
        async with self._pool.connection() as conn, conn.transaction():
            await conn.execute(
                """
                    INSERT INTO user_consent (user_id, consented, asked_at, updated_at)
                    VALUES (%s, %s, now(), now())
                    ON CONFLICT (user_id) DO UPDATE
                    SET consented = EXCLUDED.consented, updated_at = now()
                    """,
                (user_id, consented),
            )
            if not consented:
                await conn.execute("DELETE FROM user_memory WHERE user_id = %s", (user_id,))

    async def remember(self, user_id: str, key: MemoryKey, value: str) -> bool:
        clean = validate_memory_entry(key, value)
        (vec,) = await anyio.to_thread.run_sync(self._embedder.embed, [f"{key}: {clean}"])
        embedding = np.asarray(vec, dtype=np.float32)

        async with self._pool.connection() as conn:
            cur = await conn.execute(
                "SELECT consented FROM user_consent WHERE user_id = %s", (user_id,)
            )
            row = await cur.fetchone()
            if not row or not row[0]:
                return False

            async with conn.transaction():
                if key in ("district", "lang"):
                    await conn.execute(
                        "DELETE FROM user_memory WHERE user_id = %s AND key = %s",
                        (user_id, key),
                    )
                await conn.execute(
                    """
                    INSERT INTO user_memory
                        (user_id, key, value, embedding, consent, updated_at, expires_at)
                    VALUES (%s, %s, %s, %s, true, now(), now() + interval '90 days')
                    ON CONFLICT (user_id, key, value) DO UPDATE
                    SET embedding = EXCLUDED.embedding,
                        updated_at = now(),
                        expires_at = now() + interval '90 days'
                    """,
                    (user_id, key, clean, embedding),
                )
        return True

    async def recall(self, user_id: str, query: str) -> RecalledMemory:
        async with self._pool.connection() as conn:
            cur = await conn.execute(
                "SELECT consented FROM user_consent WHERE user_id = %s", (user_id,)
            )
            row = await cur.fetchone()
            if row is None:
                return RecalledMemory(consented=False, should_ask_consent=True)
            if not row[0]:
                return RecalledMemory(consented=False, should_ask_consent=False)

            cur = await conn.execute(
                """
                SELECT key, value FROM user_memory
                WHERE user_id = %s
                  AND consent = true
                  AND key IN ('district', 'lang')
                  AND expires_at > now()
                  AND updated_at > now() - interval '90 days'
                """,
                (user_id,),
            )
            kv = {k: v for k, v in await cur.fetchall()}

            (qvec,) = await anyio.to_thread.run_sync(self._embedder.embed, [query])
            q_emb = np.asarray(qvec, dtype=np.float32)
            cur = await conn.execute(
                """
                SELECT value FROM user_memory
                WHERE user_id = %s
                  AND consent = true
                  AND key = 'household_needs'
                  AND expires_at > now()
                  AND updated_at > now() - interval '90 days'
                ORDER BY embedding <=> %s
                LIMIT 3
                """,
                (user_id, q_emb),
            )
            needs = [r[0] for r in await cur.fetchall()]
            if kv or needs:
                await conn.execute(
                    """
                    UPDATE user_memory
                    SET updated_at = now(), expires_at = now() + interval '90 days'
                    WHERE user_id = %s
                      AND consent = true
                      AND expires_at > now()
                      AND updated_at > now() - interval '90 days'
                    """,
                    (user_id,),
                )

        lang_val = kv.get("lang")
        return RecalledMemory(
            consented=True,
            should_ask_consent=False,
            district=kv.get("district"),
            lang=lang_val if lang_val in ("en", "ml") else None,  # type: ignore[arg-type]
            household_needs=needs,
        )

    async def forget(self, user_id: str) -> int:
        async with self._pool.connection() as conn, conn.transaction():
            cur = await conn.execute("DELETE FROM user_memory WHERE user_id = %s", (user_id,))
            deleted = cur.rowcount or 0
            await conn.execute("DELETE FROM user_consent WHERE user_id = %s", (user_id,))
        return deleted

    async def purge_expired(self) -> int:
        async with self._pool.connection() as conn:
            cur = await conn.execute(
                "DELETE FROM user_memory "
                "WHERE expires_at <= now() OR updated_at <= now() - interval '90 days'"
            )
            return cur.rowcount or 0

    async def maybe_capture_from_turn(
        self,
        user_id: str,
        *,
        question: str,
        district: str | None,
        lang: Lang | None,
    ) -> None:
        if district:
            await self.remember(user_id, "district", district)
        if lang:
            await self.remember(user_id, "lang", lang)
        for need in extract_household_needs(question):
            await self.remember(user_id, "household_needs", need)
