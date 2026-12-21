"""Per-interval FMP rate log: daily JSONL files written by a lifespan task.

Files are `{dir}/fmp_rate_YYYY-MM-DD.jsonl`, chosen by the UTC date of each
record's window start, so the 23:59 window stays in its own day's file.
See docs/logs/fmp_rate_log.md for the record format and how counts are taken.
"""

import asyncio
import json
from collections.abc import Awaitable, Callable
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from mi_sdk.metrics import FmpCallMeter, FmpMinuteCounts

from .logging import get_logger

Clock = Callable[[], datetime]
Sleep = Callable[[float], Awaitable[None]]


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _utc_today() -> date:
    return _utc_now().date()


def _iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


class DailyJsonlFile:
    """One JSONL file per UTC day; each append opens, writes one line and closes.

    No handle is kept open, so files can be moved or archived while the API runs.
    With `retention_days > 0`, files dated before `today - retention_days` are
    deleted at startup and whenever the day changes; 0 keeps everything.
    """

    def __init__(
        self,
        directory: str | Path,
        *,
        prefix: str = "fmp_rate",
        retention_days: int = 0,
        today: Callable[[], date] = _utc_today,
    ) -> None:
        self.directory = Path(directory)
        self._prefix = prefix
        self._retention_days = retention_days
        self._today = today
        self._last_day: date | None = None

    def path_for(self, day: date) -> Path:
        return self.directory / f"{self._prefix}_{day.isoformat()}.jsonl"

    def open_check(self) -> bool:
        """Create the directory and make sure today's file can be appended to."""
        try:
            self.directory.mkdir(parents=True, exist_ok=True)
            with self.path_for(self._today()).open("a", encoding="utf-8"):
                pass
        except OSError as exc:
            get_logger(__name__).warning(
                "fmp_rate_log_unavailable", dir=str(self.directory), error=type(exc).__name__
            )
            return False
        self._last_day = self._today()
        self.prune(self._last_day)
        return True

    def append(self, record: dict[str, Any], day: date) -> None:
        """Write one record to `day`'s file; a write error drops the line, never raises."""
        if day != self._last_day:
            self._last_day = day
            self.prune(day)
        try:
            with self.path_for(day).open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(record, separators=(",", ":")) + "\n")
        except OSError as exc:
            get_logger(__name__).warning(
                "fmp_rate_log_write_failed", day=day.isoformat(), error=type(exc).__name__
            )

    def prune(self, today: date) -> list[Path]:
        """Delete this writer's files dated before `today - retention_days`."""
        if self._retention_days <= 0:
            return []
        cutoff = today - timedelta(days=self._retention_days)
        removed: list[Path] = []
        for path in self.directory.glob(f"{self._prefix}_*.jsonl"):
            try:
                day = date.fromisoformat(path.stem[len(self._prefix) + 1 :])
            except ValueError:
                continue
            if day < cutoff:
                try:
                    path.unlink()
                    removed.append(path)
                except OSError:
                    get_logger(__name__).warning("fmp_rate_log_prune_failed", file=path.name)
        return removed


def build_record(
    counts: FmpMinuteCounts, start: datetime, end: datetime, limit_per_min: int
) -> dict[str, Any] | None:
    """The JSON record for one window, or None when nothing happened in it."""
    if counts.is_idle:
        return None
    window_sec = max((end - start).total_seconds(), 1.0)
    lookups = counts.cache_hits + counts.cache_misses
    capacity = limit_per_min * window_sec / 60
    return {
        "window_start_utc": _iso(start),
        "window_end_utc": _iso(end),
        "window_sec": round(window_sec),
        "cache_hits": counts.cache_hits,
        "cache_misses": counts.cache_misses,
        "cache_hit_ratio": round(counts.cache_hits / lookups, 4) if lookups else None,
        "fmp_upstream_calls": counts.upstream_calls,
        "fmp_limit_per_min": limit_per_min,
        "fmp_utilization_pct": round(counts.upstream_calls / capacity * 100, 2),
        "responses_429": counts.responses_429,
        "transport_errors": counts.transport_errors,
        "upstream_bytes": counts.upstream_bytes,
    }


def next_boundary(moment: datetime, interval_sec: int) -> datetime:
    """The next UTC wall-clock time that is a whole multiple of `interval_sec`."""
    epoch = moment.timestamp()
    return datetime.fromtimestamp((epoch // interval_sec + 1) * interval_sec, timezone.utc)


class FmpRateLogWriter:
    """Writes one record per active window; `close` flushes the partial last window."""

    def __init__(
        self,
        meter: FmpCallMeter,
        file: DailyJsonlFile,
        interval_sec: int,
        limit_per_min: int,
        *,
        clock: Clock = _utc_now,
        sleep: Sleep = asyncio.sleep,
    ) -> None:
        self._meter = meter
        self._file = file
        self._interval_sec = interval_sec
        self._limit_per_min = limit_per_min
        self._clock = clock
        self._sleep = sleep
        self._window_start = clock()

    def flush(self, end: datetime) -> None:
        record = build_record(
            self._meter.snapshot_and_reset(), self._window_start, end, self._limit_per_min
        )
        day = self._window_start.astimezone(timezone.utc).date()
        self._window_start = end
        if record is not None:
            self._file.append(record, day)

    async def run(self) -> None:
        """Flush at every wall-clock boundary until cancelled."""
        while True:
            boundary = next_boundary(self._clock(), self._interval_sec)
            await self._sleep(max((boundary - self._clock()).total_seconds(), 0.0))
            self.flush(boundary)

    def close(self) -> None:
        """Write the partial last window (if active)."""
        self.flush(self._clock())
