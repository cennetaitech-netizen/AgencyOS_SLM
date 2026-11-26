"""Password hashing (scrypt from the standard library) and the password rules."""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets

_N, _R, _P = 2**14, 8, 1  # ~16 MB and ~50 ms per hash: slow enough to resist guessing, fast enough to sign in
_COMMON = {
    "password1234",
    "password12345",
    "123456789012",
    "qwertyuiop12",
    "welcome12345",
    "letmein12345",
    "iloveyou1234",
    "administrator",
    "changeme1234",
    "agencyos1234",
}


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=_N, r=_R, p=_P, dklen=32)
    return f"scrypt${_N}${_R}${_P}${base64.b64encode(salt).decode()}${base64.b64encode(digest).decode()}"


def verify_password(password: str, stored: str | None) -> bool:
    if not stored:
        # Spend the same time as a real check so a missing password doesn't show up in response times.
        hashlib.scrypt(password.encode(), salt=b"0" * 16, n=_N, r=_R, p=_P, dklen=32)
        return False
    try:
        algo, n, r, p, salt, digest = stored.split("$")
        if algo != "scrypt":
            return False
        check = hashlib.scrypt(password.encode(), salt=base64.b64decode(salt), n=int(n), r=int(r), p=int(p), dklen=32)
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(check, base64.b64decode(digest))


def password_problem(password: str, email: str = "") -> str | None:
    """Why a new password isn't acceptable, or None."""
    if len(password) < 12:
        return "Use at least 12 characters."
    if len(password) > 128:
        return "Use at most 128 characters."
    lower = password.lower()
    if lower in _COMMON or len(set(lower)) < 5:
        return "That password is too easy to guess."
    local = email.split("@")[0].lower()
    if len(local) >= 4 and local in lower:
        return "Don't use your email address in the password."
    return None


def temporary_password() -> str:
    """A random first password an admin can pass on; the person must change it when they sign in."""
    return secrets.token_urlsafe(12)
