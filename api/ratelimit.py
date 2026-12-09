"""Per-client-IP sliding-window rate limits for endpoints that cost money or do network I/O.

Keyed by IP address rather than session id, so rotating session ids does not get around them.
"""

from __future__ import annotations

import threading
import time
from collections import OrderedDict, deque
from typing import Any

from fastapi import Depends, HTTPException, Request

LIMITS: dict[str, tuple[int, int]] = {"feed": (20, 600), "analyse": (12, 600), "orders": (60, 600), "drill": (10, 600)}
MAX_TRACKED = 5000  # bound memory: the oldest client entries are dropped first

_hits: OrderedDict[tuple[str, str], deque[float]] = OrderedDict()
_lock = threading.Lock()


def rate_limit(action: str) -> Any:
    """Route dependency enforcing LIMITS[action] (max calls per window of seconds) for the caller's address."""

    def check(request: Request) -> None:
        limit, window = LIMITS[action]  # read per request, so limits can be tuned at runtime
        key = (request.client.host if request.client else "unknown", action)
        now = time.time()
        with _lock:
            q = _hits.pop(key, deque())
            while q and now - q[0] > window:
                q.popleft()
            _hits[key] = q
            if len(q) >= limit:
                raise HTTPException(429, f"Too many {action} requests from this address. Try again in a few minutes.")
            q.append(now)
            while len(_hits) > MAX_TRACKED:
                _hits.popitem(last=False)

    return Depends(check)
