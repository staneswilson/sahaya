from datetime import UTC, datetime, timedelta

import pytest

from api.memory import (
    InMemoryUserMemory,
    contains_pii_or_health,
    extract_household_needs,
    new_anonymous_user_id,
    sign_user_id,
    validate_memory_entry,
    verify_user_token,
)
from api.rag.embeddings import HashEmbedder


def test_pii_and_allowlist_validation() -> None:
    assert contains_pii_or_health("call me at +91 9876543210")
    assert contains_pii_or_health("email me test@example.com")
    assert contains_pii_or_health("my name is Arun")
    assert contains_pii_or_health("patient has diabetes")

    assert validate_memory_entry("district", "Trichur") == "Thrissur"
    assert validate_memory_entry("lang", "ml") == "ml"
    with pytest.raises(ValueError):
        validate_memory_entry("phone", "9876543210")
    with pytest.raises(ValueError):
        validate_memory_entry("district", "Nowhere")
    with pytest.raises(ValueError):
        validate_memory_entry("household_needs", "my name is Ravi")

    needs = extract_household_needs("We have an elderly parent and an infant at home.")
    assert "elderly family member" in needs
    assert "young child or infant in household" in needs


def test_signed_user_tokens_cannot_be_forged() -> None:
    secret = "test-secret"
    uid = new_anonymous_user_id()
    tok = sign_user_id(uid, secret)
    assert verify_user_token(tok, secret) == uid
    assert verify_user_token(tok + "x", secret) is None
    assert verify_user_token("web:other.bad", secret) is None


@pytest.mark.anyio
async def test_memory_consent_isolation_expiry_and_forget() -> None:
    now = [datetime(2026, 7, 1, 12, 0, tzinfo=UTC)]
    store = InMemoryUserMemory(HashEmbedder(), now=lambda: now[0])

    # Before consent: asks once, stores nothing.
    r0 = await store.recall("user-a", "flood?")
    assert not r0.consented and r0.should_ask_consent
    assert await store.remember("user-a", "district", "Thrissur") is False

    # User A consents; User B never sees User A's memory.
    await store.set_consent("user-a", True)
    await store.maybe_capture_from_turn(
        "user-a",
        question="We have an elderly grandparent in Thrissur",
        district="Thrissur",
        lang="ml",
    )
    ra = await store.recall("user-a", "elderly evacuation")
    assert ra.consented and ra.district == "Thrissur" and ra.lang == "ml"
    assert "elderly family member" in ra.household_needs
    assert "user is in Thrissur" in (ra.summary or "")

    await store.set_consent("user-b", True)
    rb = await store.recall("user-b", "elderly evacuation")
    assert rb.district is None and rb.household_needs == []

    # Activity at day 60 refreshes the 90-day inactivity TTL.
    now[0] += timedelta(days=60)
    active_at_60 = await store.recall("user-a", "flood")
    assert active_at_60.district == "Thrissur"

    now[0] += timedelta(days=60)  # day 120 total, 60 since last activity -> still alive
    active_at_120 = await store.recall("user-a", "flood")
    assert active_at_120.district == "Thrissur"

    # Expires after 90 days of inactivity (day 120 + 91 = 211).
    now[0] += timedelta(days=91)
    expired = await store.recall("user-a", "flood")
    assert expired.district is None and expired.household_needs == []

    # /forget deletes everything including consent state.
    await store.remember("user-a", "district", "Idukki")
    await store.forget("user-a")
    after_forget = await store.recall("user-a", "flood")
    assert after_forget.should_ask_consent and after_forget.district is None
