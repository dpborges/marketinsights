"""Protocols for the response cache store and the market calendar."""

from datetime import date, time
from typing import Protocol


class Cache(Protocol):
    """Key-value store for serialized per-item results."""

    async def get_many(self, keys: list[str]) -> dict[str, str]:
        """Return the values found; missing keys are omitted. Never raises."""
        ...

    async def set_many(self, items: dict[str, str], expire_at: int) -> None:
        """Write every item to expire at the Unix timestamp `expire_at`. Never raises."""
        ...


class MarketCalendar(Protocol):
    """Trading days and closing times, in America/New_York local time."""

    def is_trading_day(self, day: date) -> bool: ...

    def close_time(self, day: date) -> time:
        """Closing time for a trading day (16:00, or 13:00 on early-close days)."""
        ...
