"""FMP call meter counters.

Run: uv run pytest tests/sdk/test_fmp_meter.py --no-cov -q
"""

from mi_sdk.metrics import FmpCallMeter, FmpMinuteCounts, fmp_meter, get_fmp_meter


def test_counts_and_snapshot_resets() -> None:
    meter = FmpCallMeter()
    assert meter.snapshot_and_reset().is_idle

    meter.record_request()
    meter.record_request()
    meter.record_response(200, 1200)
    meter.record_response(429, 80)
    meter.record_transport_error()
    meter.record_cache_hit()
    meter.record_cache_hit()
    meter.record_cache_miss()

    counts = meter.snapshot_and_reset()
    assert counts == FmpMinuteCounts(
        upstream_calls=2,
        responses_429=1,
        transport_errors=1,
        upstream_bytes=1280,
        cache_hits=2,
        cache_misses=1,
    )
    assert not counts.is_idle
    assert meter.snapshot_and_reset() == FmpMinuteCounts()


def test_singleton() -> None:
    assert get_fmp_meter() is fmp_meter
