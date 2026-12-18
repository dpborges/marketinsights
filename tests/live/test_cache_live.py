"""Live cache round trip: real FMP call, then the same request served from Redis.

Excluded from normal runs. Needs the dev stack (API on :8000, Redis on :6379),
MARKET_FMP_API_KEY, and ADMIN_API_KEY in .env (the running API must have it too).

Run: uv run pytest -m live --no-cov -q
"""

import json
import os
from collections.abc import AsyncIterator

import httpx
import pytest
from dotenv import dotenv_values
from redis import asyncio as redis_async

pytestmark = pytest.mark.live

API = os.environ.get("LIVE_API_URL", "http://localhost:8000")
REDIS = os.environ.get("LIVE_REDIS_URL", "redis://localhost:6379/0")
SYMBOL = "AAPL"
STOP_LOSS = f"/api/v1/calculation/stop-loss?symbols={SYMBOL}&horizons=SHORT"
RISK_REWARD = f"/api/v1/calculation/risk-reward?symbols={SYMBOL}&horizons=SHORT"


def admin_key() -> str:
    key = os.environ.get("ADMIN_API_KEY") or dotenv_values(".env").get("ADMIN_API_KEY")
    if not key:
        pytest.skip("ADMIN_API_KEY is not set in the environment or .env")
    return key


@pytest.fixture
async def redis() -> AsyncIterator[redis_async.Redis]:
    client = redis_async.Redis.from_url(REDIS, decode_responses=True)
    try:
        await client.ping()
    except Exception:
        pytest.skip(f"Redis not reachable at {REDIS}")
    yield client
    await client.aclose()


@pytest.fixture
async def api() -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(base_url=API, timeout=60) as client:
        try:
            await client.get("/health/live")
        except httpx.HTTPError:
            pytest.skip(f"API not reachable at {API}")
        yield client


@pytest.mark.parametrize(
    "path,namespace",
    [(STOP_LOSS, "stop_loss"), (RISK_REWARD, "risk_reward")],
)
async def test_second_request_served_from_cache(
    api: httpx.AsyncClient, redis: redis_async.Redis, path: str, namespace: str
) -> None:
    headers = {"X-Admin-Key": admin_key()}
    state = await api.get("/api/v1/admin/cache", headers=headers)
    assert state.status_code == 200, state.text
    was_enabled = state.json()["enabled"]

    pattern = f"mi:{namespace}:v1:{SYMBOL}:SHORT:*"
    stale = [key async for key in redis.scan_iter(match=pattern)]
    if stale:
        await redis.delete(*stale)

    try:
        await api.put("/api/v1/admin/cache", json={"enabled": True}, headers=headers)

        live = await api.get(path)
        assert live.status_code == 200, live.text
        live_body = live.json()
        assert live_body["summary"]["successful"] == 1, live_body

        keys = [key async for key in redis.scan_iter(match=pattern)]
        assert len(keys) == 1, "live response was not written to Redis"
        cached_entry = await redis.get(keys[0])
        assert cached_entry is not None
        assert json.loads(cached_entry) == live_body["companies"][0]
        assert await redis.ttl(keys[0]) > 0  # has an expiry

        cached = await api.get(path)
        assert cached.status_code == 200
        assert cached.json() == live_body
    finally:
        await api.put("/api/v1/admin/cache", json={"enabled": was_enabled}, headers=headers)
