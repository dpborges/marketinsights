"""Counters for FMP upstream calls and response-cache lookups.

The counters live in this process only. Every caller runs on the event loop and
updates them without awaiting, so no lock is needed. With more than one worker
each process counts only its own calls (the same scope as `CacheSwitch`).
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class FmpMinuteCounts:
    """Counts collected since the previous snapshot."""

    upstream_calls: int = 0
    responses_429: int = 0
    transport_errors: int = 0
    upstream_bytes: int = 0
    cache_hits: int = 0
    cache_misses: int = 0

    @property
    def is_idle(self) -> bool:
        return self == FmpMinuteCounts()


class FmpCallMeter:
    """Mutable counters, read and zeroed together by `snapshot_and_reset`."""

    def __init__(self) -> None:
        self._reset()

    def _reset(self) -> None:
        self.upstream_calls = 0
        self.responses_429 = 0
        self.transport_errors = 0
        self.upstream_bytes = 0
        self.cache_hits = 0
        self.cache_misses = 0

    def record_request(self) -> None:
        """One outbound HTTP request to FMP (counted even if it then fails)."""
        self.upstream_calls += 1

    def record_response(self, status: int, nbytes: int) -> None:
        if status == 429:
            self.responses_429 += 1
        self.upstream_bytes += max(nbytes, 0)

    def record_transport_error(self) -> None:
        """A request that got no HTTP response (timeout, connection error)."""
        self.transport_errors += 1

    def record_cache_hit(self) -> None:
        self.cache_hits += 1

    def record_cache_miss(self) -> None:
        self.cache_misses += 1

    def snapshot_and_reset(self) -> FmpMinuteCounts:
        counts = FmpMinuteCounts(
            upstream_calls=self.upstream_calls,
            responses_429=self.responses_429,
            transport_errors=self.transport_errors,
            upstream_bytes=self.upstream_bytes,
            cache_hits=self.cache_hits,
            cache_misses=self.cache_misses,
        )
        self._reset()
        return counts


fmp_meter = FmpCallMeter()


def get_fmp_meter() -> FmpCallMeter:
    """The process-wide meter used by FMP clients and the response cache."""
    return fmp_meter
