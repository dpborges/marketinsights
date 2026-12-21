"""Metered FMP httpx client: requests, 429s, bytes and transport errors are counted.

Run: uv run pytest tests/test_fmp_metered_client.py --no-cov -q
"""

from collections.abc import Iterator

import httpx
import pytest

from mi_sdk.metrics import get_fmp_meter
from mi_sdk.providers.fmp.metered_client import fmp_async_client


@pytest.fixture(autouse=True)
def fresh_meter() -> Iterator[None]:
    get_fmp_meter().snapshot_and_reset()
    yield
    get_fmp_meter().snapshot_and_reset()


async def test_counts_success_and_rate_limited_responses() -> None:
    body = b'[{"symbol":"AAPL"}]'

    def respond(request: httpx.Request) -> httpx.Response:
        status = 429 if request.url.params.get("symbol") == "LIMIT" else 200
        return httpx.Response(status, content=body)

    async with fmp_async_client(5.0, transport=httpx.MockTransport(respond)) as client:
        ok = await client.get("https://fmp.test/quote", params={"symbol": "AAPL"})
        limited = await client.get("https://fmp.test/quote", params={"symbol": "LIMIT"})

    assert ok.json() == [{"symbol": "AAPL"}]
    assert limited.status_code == 429
    counts = get_fmp_meter().snapshot_and_reset()
    assert counts.upstream_calls == 2
    assert counts.responses_429 == 1
    assert counts.upstream_bytes == 2 * len(body)
    assert counts.transport_errors == 0


async def test_counts_transport_error_as_attempt() -> None:
    def fail(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down", request=request)

    async with fmp_async_client(5.0, transport=httpx.MockTransport(fail)) as client:
        with pytest.raises(httpx.ConnectError):
            await client.get("https://fmp.test/quote")

    counts = get_fmp_meter().snapshot_and_reset()
    assert (counts.upstream_calls, counts.transport_errors, counts.upstream_bytes) == (1, 1, 0)
