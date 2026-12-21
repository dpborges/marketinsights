"""Per-item read-through caching shared by SDK services.

Flow per request: one MGET for every item key, compute only the misses with
the service's own per-item function, then one pipelined write of the
successful results with an absolute expiry from the service's policy. Errors
raised by the per-item function are never cached.
"""

import json
import logging
import random
from collections.abc import Awaitable, Callable, Sequence
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any, TypeVar

from ..interfaces.cache import Cache, MarketCalendar
from ..metrics.fmp_meter import get_fmp_meter
from .policies import ExpiryPolicy, expiry_ts

logger = logging.getLogger(__name__)

T = TypeVar("T")
Fetch = Callable[[str], Awaitable[Any]]


def make_key(namespace: str, version: str, item: str, *params: str) -> str:
    """`mi:{namespace}:{version}:{ITEM}[:{params}]`."""
    parts = ["mi", namespace, version, item.upper()]
    if params:
        parts.append(":".join(params))
    return ":".join(parts)


def _encode(value: Any) -> Any:
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, datetime):
        if value.tzinfo is None:
            raise TypeError("naive datetime cannot be cached")
        return value.astimezone(timezone.utc).isoformat()
    if isinstance(value, date):
        return value.isoformat()
    raise TypeError(f"{type(value).__name__} is not JSON serializable")


def dumps(value: Any) -> str:
    """JSON with Decimals as strings and timestamps as ISO-8601 UTC."""
    return json.dumps(value, default=_encode, separators=(",", ":"))


class ResponseCache:
    """Cache store + market calendar + clock, injected into SDK services."""

    def __init__(
        self,
        cache: Cache,
        calendar: MarketCalendar,
        *,
        clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
        jitter: Callable[[int, int], int] = random.randint,
    ) -> None:
        self.cache = cache
        self.calendar = calendar
        self._clock = clock
        self._jitter = jitter

    async def run(
        self,
        policy: ExpiryPolicy,
        items: Sequence[str],
        key_for: Callable[[str], str],
        fetch: Fetch,
        collect: Callable[[Fetch], Awaitable[T]],
    ) -> T:
        """Run `collect` with a per-item fetch that reads and fills the cache.

        `collect` is the service's existing batch logic (e.g. `collect_batch`);
        it receives a drop-in replacement for `fetch`, so response building,
        ordering and error handling stay exactly as they are without a cache.
        """
        keys = {item: key_for(item) for item in items}
        hits: dict[str, Any] = {}
        try:
            raw = await self.cache.get_many(list(dict.fromkeys(keys.values())))
        except Exception:  # fail open, whatever the store
            logger.warning("cache read failed; serving live", exc_info=True)
            raw = {}
        for key, text in raw.items():
            try:
                hits[key] = json.loads(text)
            except ValueError:
                logger.warning("ignoring unreadable cache entry %s", key)

        fresh: dict[str, Any] = {}

        async def cached_fetch(item: str) -> Any:
            key = keys.get(item) or key_for(item)
            if key in hits:
                get_fmp_meter().record_cache_hit()
                return hits[key]
            get_fmp_meter().record_cache_miss()
            value = await fetch(item)  # errors propagate and are never cached
            fresh[key] = value
            return value

        result = await collect(cached_fetch)

        if fresh:
            try:
                payload = {key: dumps(value) for key, value in fresh.items()}
                expire_at = expiry_ts(policy, self._clock(), self.calendar, self._jitter)
                await self.cache.set_many(payload, expire_at)
            except Exception:  # fail open
                logger.warning("cache write failed; skipped", exc_info=True)
        return result


async def run_cached(
    response_cache: ResponseCache | None,
    policy: ExpiryPolicy,
    items: Sequence[str],
    key_for: Callable[[str], str],
    fetch: Fetch,
    collect: Callable[[Fetch], Awaitable[T]],
) -> T:
    """`ResponseCache.run`, or plain `collect(fetch)` when no cache is configured."""
    if response_cache is None:
        return await collect(fetch)
    return await response_cache.run(policy, items, key_for, fetch, collect)
