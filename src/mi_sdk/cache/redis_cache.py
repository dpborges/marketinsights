"""Redis-backed cache store that fails open."""

import asyncio
import logging
from typing import Any

from redis.exceptions import RedisError

from .switch import CacheSwitch

logger = logging.getLogger(__name__)

_FAILURES = (RedisError, OSError, asyncio.TimeoutError)


class RedisCache:
    """`Cache` over an async Redis client.

    When the switch is off, reads miss and writes are skipped. Redis errors and
    timeouts are logged and treated as misses, so a cache problem never fails
    a request.
    """

    def __init__(self, client: Any, switch: CacheSwitch) -> None:
        self._client = client
        self._switch = switch

    async def get_many(self, keys: list[str]) -> dict[str, str]:
        if not keys or not self._switch.enabled:
            return {}
        try:
            values = await self._client.mget(keys)
        except _FAILURES as exc:
            logger.warning("cache read failed; serving live: %s", type(exc).__name__)
            return {}
        found: dict[str, str] = {}
        for key, value in zip(keys, values, strict=False):
            if value is None:
                continue
            found[key] = value.decode() if isinstance(value, bytes) else str(value)
        return found

    async def set_many(self, items: dict[str, str], expire_at: int) -> None:
        if not items or not self._switch.enabled:
            return
        try:
            pipe = self._client.pipeline(transaction=False)
            for key, value in items.items():
                pipe.set(key, value, exat=expire_at)
            await pipe.execute()
        except _FAILURES as exc:
            logger.warning("cache write failed; skipped: %s", type(exc).__name__)
