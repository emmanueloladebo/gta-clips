"""
In-memory sliding-window rate limiter.

Applied to login and registration endpoints to prevent brute-force and spam.
Resets on process restart, which is fine for a single-instance deployment.
For multiple API workers, swap the store for Redis.
"""
from __future__ import annotations

import time
from collections import defaultdict
from threading import Lock
from typing import Tuple

from fastapi import HTTPException, Request, status

from packages.shared.config import settings


class _SlidingWindow:
    """Thread-safe sliding-window counter keyed by string (IP address)."""

    def __init__(self) -> None:
        self._hits: dict[str, list[float]] = defaultdict(list)
        self._lock = Lock()

    def check(self, key: str, limit: int, window_seconds: int) -> Tuple[bool, int]:
        """Return (allowed, seconds_until_next_slot)."""
        now = time.monotonic()
        cutoff = now - window_seconds
        with self._lock:
            timestamps = self._hits[key]
            # Prune old entries
            self._hits[key] = timestamps = [t for t in timestamps if t > cutoff]
            if len(timestamps) >= limit:
                wait = int(timestamps[0] - cutoff) + 1
                return False, wait
            timestamps.append(now)
            return True, 0

    def cleanup(self, max_age: float = 3600) -> None:
        """Drop keys with no recent hits. Called occasionally to prevent memory leak."""
        now = time.monotonic()
        cutoff = now - max_age
        with self._lock:
            dead = [k for k, v in self._hits.items() if not v or v[-1] < cutoff]
            for k in dead:
                del self._hits[k]


_window = _SlidingWindow()
_cleanup_counter = 0


def _client_ip(request: Request) -> str:
    # X-Real-IP is set by our nginx from $remote_addr, so it cannot be spoofed
    # by the client. Fall back to the last X-Forwarded-For hop (the one our own
    # proxy appended) rather than the first, which a client can forge.
    real_ip = request.headers.get("x-real-ip")
    if real_ip:
        return real_ip.strip()[:64]
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[-1].strip()[:64]
    if request.client:
        return request.client.host or "unknown"
    return "unknown"


def check_login_rate(request: Request) -> None:
    """Raise 429 if this IP has exceeded the login attempt limit."""
    global _cleanup_counter
    _cleanup_counter += 1
    if _cleanup_counter % 100 == 0:
        _window.cleanup()

    ip = _client_ip(request)
    allowed, wait = _window.check(
        f"login:{ip}",
        settings.LOGIN_RATE_LIMIT,
        settings.LOGIN_RATE_WINDOW_SECONDS,
    )
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Too many login attempts. Try again in {wait} seconds.",
            headers={"Retry-After": str(wait)},
        )


def check_register_rate(request: Request) -> None:
    """Raise 429 if this IP has exceeded the registration limit (3 per hour)."""
    ip = _client_ip(request)
    allowed, wait = _window.check(f"register:{ip}", 3, 3600)
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Too many registration attempts. Try again in {wait} seconds.",
            headers={"Retry-After": str(wait)},
        )
