"""Password hashing, opaque tokens, rate limiting."""
from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import threading
import time
from collections import defaultdict, deque

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

_ph = PasswordHasher(time_cost=3, memory_cost=64 * 1024, parallelism=2)
EMAIL_RE = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]{2,}$")


def hash_password(password: str) -> str:
    return _ph.hash(password)


def verify_password(stored: str, password: str) -> bool:
    try:
        return _ph.verify(stored, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


_DUMMY = None


def burn_password_time(password: str) -> None:
    """Spend similar CPU for unknown accounts (avoid user enumeration by timing)."""
    global _DUMMY
    if _DUMMY is None:
        _DUMMY = _ph.hash("not-a-real-password-" + secrets.token_hex(4))
    verify_password(_DUMMY, password or "x")


def password_problem(password: str) -> str | None:
    if not isinstance(password, str) or len(password) < 10:
        return "Şifrə ən azı 10 simvol olmalıdır."
    if len(password) > 128:
        return "Şifrə ən çoxu 128 simvol ola bilər."
    if password.isdigit() or password.isalpha():
        return "Şifrədə həm hərf, həm də rəqəm və ya simvol olmalıdır."
    return None


def new_token(nbytes: int = 32) -> str:
    return secrets.token_urlsafe(nbytes)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def safe_equals(a: str, b: str) -> bool:
    return hmac.compare_digest((a or "").encode(), (b or "").encode())


class RateLimiter:
    """Sliding-window limiter, per process. Behind several workers use the DB-backed login limiter as well
    (see auth.login) or put a shared limiter (reverse proxy / Redis) in front."""

    def __init__(self):
        self.hits: dict[str, deque] = defaultdict(deque)
        self.lock = threading.Lock()

    def hit(self, key: str, limit: int, window: float) -> bool:
        now = time.monotonic()
        with self.lock:
            q = self.hits[key]
            while q and now - q[0] > window:
                q.popleft()
            if len(q) >= limit:
                return False
            q.append(now)
            return True

    def reset(self) -> None:
        with self.lock:
            self.hits.clear()
