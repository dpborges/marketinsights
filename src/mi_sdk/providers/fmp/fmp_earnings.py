"""Internal asynchronous adapter for FMP earnings data (growth rows and report estimates)."""

from typing import Any

import httpx
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from ..common.exceptions import ProviderError
from .metered_client import fmp_async_client

SUPPORTED_PERIODS = ("quarter", "annual")
MAX_LIMIT = 40
MAX_REPORT_LIMIT = 100


class _EarningsSettings(BaseSettings):
    api_key: str = Field(default="", validation_alias="MARKET_FMP_API_KEY", repr=False)
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


def _bad_request(message: str) -> ProviderError:
    return ProviderError(message, provider="FMP", error_code="BAD_REQUEST", retryable=False)


class FMPEarningsAdapter:
    """Retrieve raw earnings JSON without mapping provider fields."""

    def __init__(self, api_key: str | None = None, timeout: float = 30.0) -> None:
        self._api_key = api_key if api_key is not None else _EarningsSettings().api_key
        if not self._api_key.strip():
            raise ProviderError(
                "Set MARKET_FMP_API_KEY in the environment or .env file.",
                provider="FMP",
                error_code="CONFIGURATION_ERROR",
            )
        self.timeout = timeout
        self.base_url = "https://financialmodelingprep.com/stable"

    async def get_quarterly_earnings(
        self, symbol: str, period: str = "quarter", limit: int = 8
    ) -> Any:
        """Return raw income-statement growth rows (newest first) for one symbol, e.g. IBM.

        period is "quarter" or "annual"; limit is the number of periods, 1 to 40.
        """
        symbol = self._validate_symbol(symbol)
        if not isinstance(period, str) or period.strip().lower() not in SUPPORTED_PERIODS:
            raise _bad_request(f"period must be one of: {', '.join(SUPPORTED_PERIODS)}.")
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= MAX_LIMIT:
            raise _bad_request(f"limit must be an integer from 1 to {MAX_LIMIT}.")
        return await self._request(
            "income-statement-growth",
            {"symbol": symbol, "period": period.strip().lower(), "limit": str(limit)},
        )

    async def get_earnings_reports(self, symbol: str, limit: int = 50) -> Any:
        """Return raw earnings report rows (actual vs. estimated EPS and revenue), e.g. NVDA.

        Rows are newest first and include upcoming reports with null actuals;
        limit is the number of rows, 1 to 100.
        """
        symbol = self._validate_symbol(symbol)
        if (
            isinstance(limit, bool)
            or not isinstance(limit, int)
            or not 1 <= limit <= MAX_REPORT_LIMIT
        ):
            raise _bad_request(f"limit must be an integer from 1 to {MAX_REPORT_LIMIT}.")
        return await self._request("earnings", {"symbol": symbol, "limit": str(limit)})

    @staticmethod
    def _validate_symbol(symbol: str) -> str:
        if not isinstance(symbol, str) or not symbol.strip():
            raise _bad_request("Provide one non-empty stock symbol as a string.")
        symbol = symbol.strip().upper()
        if "," in symbol or any(character.isspace() for character in symbol):
            raise _bad_request("Provide only one stock symbol, not multiple symbols.")
        return symbol

    async def _request(self, endpoint: str, params: dict[str, str]) -> Any:
        """Apply shared transport and error handling to earnings endpoints."""
        try:
            async with fmp_async_client(self.timeout) as client:
                response = await client.get(
                    f"{self.base_url}/{endpoint}", params={**params, "apikey": self._api_key}
                )
                response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            status = exc.response.status_code
            code, message = {
                400: ("BAD_REQUEST", "Earnings request was rejected."),
                401: ("INVALID_API_KEY", "Earnings provider authentication failed."),
                402: ("FORBIDDEN_PLAN_LIMIT", "Earnings data access is not authorized."),
                403: ("FORBIDDEN_PLAN_LIMIT", "Earnings data access is not authorized."),
                404: ("SYMBOL_NOT_FOUND", "Earnings data was not found."),
                429: ("RATE_LIMIT_EXCEEDED", "Earnings provider rate limit exceeded."),
            }.get(
                status,
                (
                    "PROVIDER_UNAVAILABLE" if status >= 500 else "PROVIDER_ERROR",
                    f"Earnings request failed (HTTP {status}).",
                ),
            )
            raise ProviderError(
                message=message,
                provider="FMP",
                error_code=code,
                status_code=status,
                retryable=status == 429 or status >= 500,
            ) from None
        except httpx.TimeoutException:
            raise ProviderError(
                message="Earnings provider request timed out.",
                provider="FMP",
                error_code="PROVIDER_TIMEOUT",
                retryable=True,
            ) from None
        except httpx.HTTPError:
            raise ProviderError(
                message="Unable to connect to the earnings provider.",
                provider="FMP",
                error_code="PROVIDER_UNAVAILABLE",
                retryable=True,
            ) from None
        try:
            payload = response.json()
        except ValueError:
            raise ProviderError(
                message="Earnings provider returned invalid JSON.",
                provider="FMP",
                error_code="PROVIDER_ERROR",
                status_code=response.status_code,
            ) from None
        if isinstance(payload, dict) and any(
            key in payload for key in ("Error Message", "error", "Error")
        ):
            raise ProviderError(
                message="Earnings provider returned an error response.",
                provider="FMP",
                error_code="PROVIDER_ERROR",
                status_code=response.status_code,
            )
        return payload
