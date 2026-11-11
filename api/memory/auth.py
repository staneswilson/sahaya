"""Signed user identity helpers so callers cannot spoof another user's memory."""

import hashlib
import hmac
import secrets


def sign_user_id(user_id: str, secret: str) -> str:
    """Create a token '<user_id>.<hmac>' verified before reading/writing memory."""
    sig = hmac.new(secret.encode("utf-8"), user_id.encode("utf-8"), hashlib.sha256).hexdigest()[:32]
    return f"{user_id}.{sig}"


def verify_user_token(token: str, secret: str) -> str | None:
    """Verify '<user_id>.<hmac>' in constant time and return user_id, or None."""
    user_id, sep, sig = token.rpartition(".")
    if not sep or not user_id or not sig:
        return None
    expected = sign_user_id(user_id, secret).rpartition(".")[2]
    return user_id if hmac.compare_digest(sig, expected) else None


def new_anonymous_user_id() -> str:
    return f"web:{secrets.token_urlsafe(16)}"
