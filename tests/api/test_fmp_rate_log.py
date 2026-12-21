"""FMP rate log: record building, file writer, interval loop and lifespan wiring.

Run: uv run pytest tests/api/test_fmp_rate_log.py --no-cov -q
"""

import asyncio
import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from mi_api.config import APISettings, Environment
from mi_api.main import create_app
from mi_api.observability.fmp_rate_log import (
    DailyJsonlFile,
    FmpRateLogWriter,
    build_record,
    next_boundary,
)
from mi_sdk.metrics import FmpCallMeter, FmpMinuteCounts, get_fmp_meter

START = datetime(2026, 12, 21, 13, 38, tzinfo=timezone.utc)


DAY = START.date()


@pytest.fixture
def rate_file(tmp_path: Path) -> DailyJsonlFile:
    rate_file = DailyJsonlFile(tmp_path / "fmp_rate", today=lambda: DAY)
    assert rate_file.open_check()
    return rate_file


def lines(path: Path) -> list[dict[str, object]]:
    return [json.loads(line) for line in path.read_text().splitlines()]


def test_idle_window_has_no_record() -> None:
    assert build_record(FmpMinuteCounts(), START, START + timedelta(seconds=60), 300) is None


def test_record_fields() -> None:
    counts = FmpMinuteCounts(
        upstream_calls=17, cache_hits=129, cache_misses=13, responses_429=1, upstream_bytes=48213
    )
    record = build_record(counts, START, START + timedelta(seconds=60), 300)
    assert record == {
        "window_start_utc": "2026-12-21T13:38:00Z",
        "window_end_utc": "2026-12-21T13:39:00Z",
        "window_sec": 60,
        "cache_hits": 129,
        "cache_misses": 13,
        "cache_hit_ratio": 0.9085,
        "fmp_upstream_calls": 17,
        "fmp_limit_per_min": 300,
        "fmp_utilization_pct": 5.67,
        "responses_429": 1,
        "transport_errors": 0,
        "upstream_bytes": 48213,
    }


def test_ratio_null_without_lookups_and_utilization_scales_with_window() -> None:
    record = build_record(
        FmpMinuteCounts(upstream_calls=15), START, START + timedelta(seconds=30), 300
    )
    assert record is not None
    assert record["cache_hit_ratio"] is None
    assert record["fmp_utilization_pct"] == 10.0  # 15 of 150 allowed in 30 s


def test_next_boundary_aligns_to_wall_clock() -> None:
    assert next_boundary(START + timedelta(seconds=12.5), 60) == START + timedelta(seconds=60)
    assert next_boundary(START, 60) == START + timedelta(seconds=60)


def test_daily_file_names(rate_file: DailyJsonlFile, tmp_path: Path) -> None:
    assert rate_file.path_for(DAY) == tmp_path / "fmp_rate" / "fmp_rate_2026-12-21.jsonl"
    assert rate_file.path_for(DAY).exists()  # created by open_check


def test_unusable_dir_fails_open_check(tmp_path: Path) -> None:
    blocker = tmp_path / "file"
    blocker.write_text("x")
    assert not DailyJsonlFile(blocker / "fmp_rate").open_check()


def test_midnight_window_stays_in_its_own_day(rate_file: DailyJsonlFile) -> None:
    meter = FmpCallMeter()
    midnight = datetime(2026, 12, 22, tzinfo=timezone.utc)
    now = [midnight - timedelta(seconds=60)]
    writer = FmpRateLogWriter(meter, rate_file, 60, 300, clock=lambda: now[0])
    meter.record_request()
    writer.flush(midnight)  # 23:59 -> 00:00
    meter.record_request()
    writer.flush(midnight + timedelta(seconds=60))  # 00:00 -> 00:01

    first = lines(rate_file.path_for(date(2026, 12, 21)))
    second = lines(rate_file.path_for(date(2026, 12, 22)))
    assert [r["window_start_utc"] for r in first] == ["2026-12-21T23:59:00Z"]
    assert [r["window_start_utc"] for r in second] == ["2026-12-22T00:00:00Z"]


def test_retention_prunes_old_files_only(tmp_path: Path) -> None:
    directory = tmp_path / "fmp_rate"
    directory.mkdir()
    for name in [
        "fmp_rate_2026-12-17.jsonl",
        "fmp_rate_2026-12-18.jsonl",
        "fmp_rate_2026-12-19.jsonl",
        "fmp_rate_2026-12-21.jsonl",
        "fmp_rate_notes.jsonl",
        "other_2026-01-01.jsonl",
    ]:
        (directory / name).write_text("")

    keep_all = DailyJsonlFile(directory, retention_days=0, today=lambda: DAY)
    assert keep_all.prune(DAY) == []

    rate_file = DailyJsonlFile(directory, retention_days=2, today=lambda: DAY)
    assert rate_file.open_check()  # prunes at startup
    assert sorted(p.name for p in directory.iterdir()) == [
        "fmp_rate_2026-12-19.jsonl",
        "fmp_rate_2026-12-21.jsonl",
        "fmp_rate_notes.jsonl",
        "other_2026-01-01.jsonl",
    ]


def test_retention_runs_when_the_day_changes(tmp_path: Path) -> None:
    rate_file = DailyJsonlFile(tmp_path, retention_days=1, today=lambda: DAY)
    assert rate_file.open_check()
    rate_file.append({"n": 1}, DAY + timedelta(days=2))
    assert not rate_file.path_for(DAY).exists()
    assert lines(rate_file.path_for(DAY + timedelta(days=2))) == [{"n": 1}]


async def test_loop_writes_active_windows_skips_idle_and_flushes_on_close(
    rate_file: DailyJsonlFile,
) -> None:
    meter = FmpCallMeter()
    now = [START + timedelta(seconds=5)]
    windows = 0

    async def fake_sleep(seconds: float) -> None:
        nonlocal windows
        if windows == 3:
            await asyncio.Event().wait()  # park until cancelled
        now[0] += timedelta(seconds=seconds)
        windows += 1
        if windows == 1:
            meter.record_request()
            meter.record_cache_miss()
        # window 2 stays idle

    writer = FmpRateLogWriter(meter, rate_file, 60, 300, clock=lambda: now[0], sleep=fake_sleep)
    task = asyncio.create_task(writer.run())
    while windows < 3:
        await asyncio.sleep(0)
    meter.record_cache_hit()  # activity in the partial window
    now[0] += timedelta(seconds=20)
    await asyncio.sleep(0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    writer.close()

    records = lines(rate_file.path_for(DAY))
    assert [(r["window_start_utc"], r["window_end_utc"]) for r in records] == [
        ("2026-12-21T13:38:05Z", "2026-12-21T13:39:00Z"),
        ("2026-12-21T13:41:00Z", "2026-12-21T13:41:20Z"),
    ]
    assert records[0]["fmp_upstream_calls"] == 1
    assert records[1]["cache_hits"] == 1


async def test_lifespan_starts_and_stops_rate_log(tmp_path: Path) -> None:
    directory = tmp_path / "logs" / "fmp_rate"
    settings = APISettings(
        app_env=Environment.TEST,
        database_url=None,
        redis_url=None,
        fmp_rate_log_enabled=True,
        fmp_rate_log_dir=str(directory),
    )
    application = create_app(settings)
    get_fmp_meter().record_request()  # before startup: dropped
    async with application.router.lifespan_context(application):
        task = application.state.fmp_rate_task
        assert task is not None and not task.done()
        get_fmp_meter().record_request()
    assert task.done()
    today = datetime.now(timezone.utc).date()
    records = lines(directory / f"fmp_rate_{today.isoformat()}.jsonl")
    assert len(records) == 1 and records[0]["fmp_upstream_calls"] == 1


async def test_lifespan_disabled_by_default() -> None:
    settings = APISettings(
        app_env=Environment.TEST, database_url=None, redis_url=None, fmp_rate_log_enabled=False
    )
    application = create_app(settings)
    async with application.router.lifespan_context(application):
        assert application.state.fmp_rate_task is None
