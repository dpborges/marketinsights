"""Shared httpx client for FMP adapters, metered by `mi_sdk.metrics.fmp_meter`."""

import httpx

from ...metrics.fmp_meter import get_fmp_meter


class _MeteredTransport(httpx.AsyncBaseTransport):
    """Counts each outbound request, its status and wire bytes, or its transport error."""

    def __init__(self, inner: httpx.AsyncBaseTransport) -> None:
        self._inner = inner

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        meter = get_fmp_meter()
        meter.record_request()
        try:
            response = await self._inner.handle_async_request(request)
        except httpx.TransportError:
            meter.record_transport_error()
            raise
        # Read the body here so its wire size is known; the adapter reads it anyway.
        try:
            await response.aread()
        except httpx.TransportError:
            meter.record_transport_error()
            raise
        # Wire bytes when streamed; body length when the response arrived pre-loaded.
        nbytes = response.num_bytes_downloaded or len(response.content)
        meter.record_response(response.status_code, nbytes)
        return response

    async def aclose(self) -> None:
        await self._inner.aclose()


def fmp_async_client(
    timeout: float, *, transport: httpx.AsyncBaseTransport | None = None
) -> httpx.AsyncClient:
    """An `httpx.AsyncClient` whose FMP calls are counted for the rate log."""
    return httpx.AsyncClient(
        timeout=timeout,
        transport=_MeteredTransport(transport or httpx.AsyncHTTPTransport()),
    )
