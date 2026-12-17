"""NYSE trading calendar for cache expiry, backed by exchange_calendars."""

from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from ..interfaces.cache import MarketCalendar

MARKET_TZ = ZoneInfo("America/New_York")
REGULAR_CLOSE = time(16, 0)


class WeekdayCalendar:
    """Fallback calendar: Monday to Friday, 16:00 close, no holidays."""

    def is_trading_day(self, day: date) -> bool:
        return day.weekday() < 5

    def close_time(self, day: date) -> time:
        return REGULAR_CLOSE


class XNYSCalendar:
    """NYSE sessions with holidays and early closes from exchange_calendars.

    Built once (about 0.2 s) for a window around `today`. Dates outside the
    window fall back to `WeekdayCalendar`, so a long-running process keeps
    working; restart within two years to refresh the window.
    """

    def __init__(self, today: date | None = None, *, days_ahead: int = 730) -> None:
        import exchange_calendars

        start = (today or date.today()) - timedelta(days=7)
        self._start = start
        self._end = start + timedelta(days=days_ahead)
        calendar = exchange_calendars.get_calendar("XNYS", start=start, end=self._end)
        self._closes: dict[date, time] = {}
        for session, close in calendar.schedule["close"].items():
            local = close.to_pydatetime().replace(tzinfo=timezone.utc).astimezone(MARKET_TZ)
            self._closes[session.date()] = local.time().replace(tzinfo=None)
        self._fallback = WeekdayCalendar()

    def _covers(self, day: date) -> bool:
        return self._start <= day <= self._end

    def is_trading_day(self, day: date) -> bool:
        if not self._covers(day):
            return self._fallback.is_trading_day(day)
        return day in self._closes

    def close_time(self, day: date) -> time:
        return self._closes.get(day, REGULAR_CLOSE)


def now_in_market_tz(now: datetime) -> datetime:
    """Convert an aware datetime to America/New_York; reject naive values."""
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    return now.astimezone(MARKET_TZ)


__all__ = ["MARKET_TZ", "MarketCalendar", "WeekdayCalendar", "XNYSCalendar", "now_in_market_tz"]
