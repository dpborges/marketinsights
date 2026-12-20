"""Interactive earnings (growth rows and report estimates) validation."""
# Run from the repository root in PowerShell:
# $env:PYTHONPATH = 'src'; ./.venv/Scripts/python.exe -m mi_sdk.providers.fmp.fmp_earnings_run
# Append get_quarterly_earnings IBM quarter 8 for a non-interactive request.
# PERIOD and LIMIT are optional (defaults: quarter, 8), e.g. get_quarterly_earnings IBM.
# Report estimates: append get_earnings_reports NVDA 50 (LIMIT optional, default 50).
# Run from the repository root using gitbash:
# PYTHONPATH=src ./.venv/Scripts/python.exe -m mi_sdk.providers.fmp.fmp_earnings_run
# Same appended arguments, e.g. get_quarterly_earnings ORCL annual 4 or get_earnings_reports NVDA.
# On Linux/WSL: PYTHONPATH=src ./.venv/bin/python -m mi_sdk.providers.fmp.fmp_earnings_run

import asyncio
import json
import sys
from collections.abc import Sequence

from ..common.exceptions import ProviderError
from .fmp_earnings import FMPEarningsAdapter

METHODS = {
    "get_quarterly_earnings": (
        "Income statement growth rows; parameters: SYMBOL [PERIOD] [LIMIT] "
        "(e.g. IBM quarter 8; PERIOD is quarter or annual, LIMIT 1-40)"
    ),
    "get_earnings_reports": (
        "Actual vs. estimated EPS and revenue per report, upcoming included; "
        "parameters: SYMBOL [LIMIT] (e.g. NVDA 50; LIMIT 1-100)"
    ),
}

# Optional parameter defaults by position (after SYMBOL); LIMIT is always last.
DEFAULTS = {"get_quarterly_earnings": ["", "quarter", "8"], "get_earnings_reports": ["", "50"]}


async def _run(method: str, parameters: list[str]) -> None:
    adapter = FMPEarningsAdapter()
    if method == "get_earnings_reports":
        symbol, limit = parameters
        result = await adapter.get_earnings_reports(symbol, int(limit))
    else:
        symbol, period, limit = parameters
        result = await adapter.get_quarterly_earnings(symbol, period, int(limit))
    print(json.dumps({"data": result, "error": {}}, indent=2))


def _parse_limit(value: str) -> str:
    if not value.strip().isdigit():
        raise ProviderError(
            "LIMIT must be a whole number, e.g. 8.", provider="FMP", error_code="BAD_REQUEST"
        )
    return value.strip()


def main(argv: Sequence[str] | None = None) -> int:
    """Print responses or errors to stdout and return a process exit code."""
    args = list(sys.argv[1:] if argv is None else argv)
    try:
        if not args:
            print("Available methods:")
            for method, description in METHODS.items():
                print(f"  {method}: {description}")
            args = [input("Method: ").strip()]
        if args[0] not in METHODS:
            raise ProviderError(
                f"Unknown method. Choose: {', '.join(METHODS)}",
                provider="FMP",
                error_code="BAD_REQUEST",
            )
        defaults = DEFAULTS[args[0]]
        if len(args) == 1 and args[0] == "get_earnings_reports":
            args.append(input("Symbol (e.g. NVDA): ").strip())
            args.append(input("Limit (1-100, default 50): ").strip() or "50")
        elif len(args) == 1:
            args.append(input("Symbol (e.g. IBM): ").strip())
            args.append(input("Period (quarter or annual, default quarter): ").strip() or "quarter")
            args.append(input("Limit (1-40, default 8): ").strip() or "8")
        if not 2 <= len(args) <= len(defaults) + 1:
            raise ProviderError(
                f"Expected parameters for {args[0]}: {METHODS[args[0]]}",
                provider="FMP",
                error_code="BAD_REQUEST",
            )
        parameters = [*args[1:], *defaults[len(args) - 1 :]]
        parameters[-1] = _parse_limit(parameters[-1])
        asyncio.run(_run(args[0], parameters))
        return 0
    except ProviderError as exc:
        print(
            json.dumps(
                {
                    "data": None,
                    "error": {
                        "message": exc.message,
                        "provider": exc.provider,
                        "error_code": exc.error_code,
                        "status_code": exc.status_code,
                        "retryable": exc.retryable,
                    },
                },
                indent=2,
            )
        )
        return 1
    except (EOFError, KeyboardInterrupt):
        print("Input cancelled before the request completed.")
        return 1
    except Exception:
        print("Error: earnings request could not be completed.")
        return 2


if __name__ == "__main__":
    sys.exit(main())
