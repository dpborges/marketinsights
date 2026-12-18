"""Per-service cache expiry policies.

Market window: 09:29 to the day's close (America/New_York) on NYSE trading
days. 09:29 is one minute before the open, so keys held overnight expire
before the bell. Outside the window, calendar-aware policies hold keys until
the next trading day's 09:29.
"""

import random
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from typing import Protocol

from ..interfaces.cache import MarketCalendar
from .calendar import MARKET_TZ, now_in_market_tz

PRE_OPEN = time(9, 29)
_MAX_SEARCH_DAYS = 31


class ExpiryPolicy(Protocol):
    @property
    def jitter_seconds(self) -> int: ...

    def expires_at(self, now: datetime, calendar: MarketCalendar) -> datetime: ...


def in_market_window(now: datetime, calendar: MarketCalendar) -> bool:
    local = now_in_market_tz(now)
    day = local.date()
    return calendar.is_trading_day(day) and PRE_OPEN <= local.time() < calendar.close_time(day)


def next_scheduled(now: datetime, times: Iterable[time], calendar: MarketCalendar) -> datetime:
    """First of `times` on a trading day strictly after `now` (in market time)."""
    local = now_in_market_tz(now)
    ordered = sorted(times)
    day = local.date()
    for _ in range(_MAX_SEARCH_DAYS):
        if calendar.is_trading_day(day):
            for moment in ordered:
                candidate = datetime.combine(day, moment, MARKET_TZ)
                if candidate > local:
                    return candidate
        day += timedelta(days=1)
    raise ValueError("No trading day found within the search window.")


@dataclass(frozen=True)
class RollingPolicy:
    """In the market window, expire `ttl_seconds` after writing; else next 09:29."""

    ttl_seconds: int
    jitter_seconds: int = 5

    def expires_at(self, now: datetime, calendar: MarketCalendar) -> datetime:
        if in_market_window(now, calendar):
            return now_in_market_tz(now) + timedelta(seconds=self.ttl_seconds)
        return next_scheduled(now, (PRE_OPEN,), calendar)


@dataclass(frozen=True)
class ScheduledPolicy:
    """Expire at fixed times of day on trading days; hold otherwise.

    Keep jitter under 60 s so a 09:29 expiry still lands before the open.
    """

    times: tuple[time, ...]
    jitter_seconds: int = 30

    def expires_at(self, now: datetime, calendar: MarketCalendar) -> datetime:
        return next_scheduled(now, self.times, calendar)


@dataclass(frozen=True)
class FixedPolicy:
    """Expire `ttl_seconds` after writing, regardless of the calendar."""

    ttl_seconds: int
    jitter_seconds: int = 0

    def expires_at(self, now: datetime, calendar: MarketCalendar) -> datetime:
        return now_in_market_tz(now) + timedelta(seconds=self.ttl_seconds)


POLICIES: dict[str, ExpiryPolicy] = {
    "CalculationService.get_stop_loss": RollingPolicy(ttl_seconds=90),
    # Same policy as CompanyService (get_price_quote), whose price it uses.
    "CalculationService.get_risk_reward": RollingPolicy(ttl_seconds=90),
    "CompanyService": RollingPolicy(ttl_seconds=90),
    "AnalystService": ScheduledPolicy(times=(PRE_OPEN, time(12, 0))),
    "SectorSummaryService": FixedPolicy(ttl_seconds=3 * 60 * 60),
}


def expiry_ts(
    policy: ExpiryPolicy,
    now: datetime,
    calendar: MarketCalendar,
    jitter: Callable[[int, int], int] = random.randint,
) -> int:
    """Unix timestamp for Redis EXAT, including random jitter."""
    expires = policy.expires_at(now, calendar)
    return int(expires.timestamp()) + jitter(0, policy.jitter_seconds)
