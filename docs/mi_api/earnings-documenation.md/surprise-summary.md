Each field in your JSON output represents either **request/window metadata**, **latest-quarter vs. rolling-average surprise metrics**, or **consecutive beat streak indicators** for SoundHound AI (`SOUN`).

### How it's built:
- A new SDK method, get_surprise_summary, calls get_actual_vs_estimates for each symbol and computes the metrics from its quarters. The calculations are in earnings_estimates.py.
- `view=llm` returns an analysis-first record per symbol (a one-line interpretation of the streaks and surprises, numbers as plain JSON numbers, definitions once); `view=standard` (default) is the response described here. See `../fastapi-endpoint-documentation/api-highlevel-documentation.md`, Response views.
- A beat means actual is strictly above the estimate. An in-line quarter or a missing value ends the streak.
- A zero estimate gives no surprise % and is left out of the averages, but the quarter can still count as a beat.
- A symbol with no reported quarters shows up in errors[] with SYMBOL_NOT_FOUND, and the other symbols still return.
- caching.md and the cache spec list the new policy and key.

### Field-by-Field Breakdown

| Field | Type | Meaning & Practical Interpretation |
| --- | --- | --- |
| `symbol` | `string` | Ticker symbol of the equity evaluated (`SOUN`). |
| `limit` | `integer` | Requested maximum lookback window (in quarters) passed into the calculation (`12`). |
| `quartersEvaluated` | `integer` | Actual number of reported quarters used after filtering out future/unreported rows (`12`). If this is less than `limit`, the ticker had fewer reported quarters with valid actuals. |
| `asOfDate` | `string` (ISO date) | Fiscal period end date (or report date, depending on your normalizer) of the most recent evaluated quarter (`2026-11-05`). |
| `latestEpsSurprisePct` | `string` (numeric) | Percentage EPS beat/miss for the single most recent quarter (`+60.00%`). Note: for small or near-zero EPS denominators, large percentage swings can look dramatic even on a few cents of variance. |
| `latestRevenueSurprisePct` | `string` (numeric) | Percentage revenue beat/miss for the most recent quarter (`+1.16%`). |
| `averageEpsSurprisePct` | `string` (numeric) | Mean EPS surprise percentage across the `quartersEvaluated` window (`-6.03%`). Shows that despite the recent 60% beat, earlier quarters in the 12-quarter lookback dragged the average negative. |
| `averageRevenueSurprisePct` | `string` (numeric) | Mean revenue surprise percentage across the window (`+6.71%`), indicating a generally consistent top-line beat profile. |
| `consecutiveEpsBeats` | `integer` | Count of uninterrupted most-recent quarters where actual EPS beat consensus (`4`). |
| `epsBeatStreakCapped` | `boolean` | `false` means the EPS streak ended before hitting the `quartersEvaluated` boundary (so `4` is a true streak, not truncated by `limit`). If `true`, you may need a larger `limit` to see the full streak. |
| `consecutiveRevenueBeats` | `integer` | Count of uninterrupted most-recent quarters where actual revenue beat consensus (`6`). |
| `revenueBeatStreakCapped` | `boolean` | `false` means the 6-quarter revenue streak was not truncated by the 12-quarter lookback window. |

### Contract & Edge-Case Notes

* **Numeric strings vs. numbers:** `latestEpsSurprisePct` through `averageRevenueSurprisePct` are serialized as strings (`"60.00"`). That preserves fixed decimal formatting for display, though clients doing math or chart sorting will need to parse them (or you can return numeric values alongside a formatted display layer).
* **Divergence signal (`latest` vs. `average`):** In `SOUN`'s case, `latestEpsSurprisePct` (`60.00`) vs. `averageEpsSurprisePct` (`-6.03`) is a classic inflection/regime-shift clue—worth checking whether the earlier misses were GAAP vs. non-GAAP mismatches or one-time charges.

