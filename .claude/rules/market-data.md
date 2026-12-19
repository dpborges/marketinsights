# Financial Data Formatting Rules

Apply these rules when presenting financial data in prose, tables, charts, or summaries. Never round, scale, or reformat raw numeric values inside code, JSON payloads, or calculation layers—format strictly at the presentation layer.

## 1. Currency & Monetary Values
- State the reporting currency and scale once in the table header, subtitle, or chart axis (e.g., `USD, in millions`) rather than repeating symbols and units on every cell.
- Use thousands separators for all values ≥ 1,000 (e.g., `1,250.40`).
- **Large statement figures** (Revenue, Assets, Cash Flow, Debt): Round to **0–1 decimal places** with scaled units (`$12.4B`, `$845.2M`, `$42.0K`).
- **Per-share figures** (EPS, dividends, share price, book value/share): Always display **2 decimal places** with currency symbol (e.g., `$2.14`, `-$0.45`).
- **Negative monetary values:** Use parentheses `(12.4M)` in formal financial statements or a leading minus sign `-$12.4M` in dashboards/prose—stay consistent within a single output.

## 2. Growth Rates & Percentages
- Treat raw decimal ratios as percentages by multiplying by 100 (e.g., `0.1418` → `14.18%`).
- Include an explicit sign (`+` / `-`) for **changes and growth rates** (e.g., `+14.2%`, `-3.5%`). Omit `+` for **levels and margins** (e.g., Gross Margin `45.2%`).
- **Precision:** Use **1 decimal place** in executive prose/charts (`+14.2%`) and **2 decimal places** in detailed analytical tables (`+14.18%`).
- **Basis points (`bps`) & percentage points (`pp`):** Use `pp` or `bps` only for differences between two percentages/margins (1 pp = 100 bps). Never express a relative percentage change in a ratio as `pp` or `bps`.

## 3. Multiples, Ratios & Share Counts
- **Valuation & leverage multiples** (P/E, EV/EBITDA, Debt/Equity): Suffix with `x` and round to **1–2 decimal places** (e.g., `18.5x`, `2.34x`).
- **Share counts:** Scale to millions or billions with **1–2 decimal places** (e.g., `15.42B` shares, `412.5M` shares), or exact integers if unscaled.

## 4. Dates, Periods & Identifiers
- Format fiscal periods consistently as `Q# FY####` (e.g., `Q2 FY2027`) or `FY####` for annual data.
- Keep tickers uppercase (`AAPL`, `ORCL`).
- Use ISO `YYYY-MM-DD` in tables/data exports and `MMM D, YYYY` (e.g., `Nov 30, 2026`) in prose headers.

## 5. Missing, Zero & Extreme Values
- **Null / undefined / non-numeric:** Display `—` or `N/A`. Never substitute `0`.
- **Exact zero:** Display `0`, `0.0%`, or `—` consistently across the table; in narrative summaries, omit inactive zero lines unless zero is analytically significant.
- **Extreme swings (`|growth| ≥ 100%` or sign flip across zero):** Include thousands separators (`+3,179.7%`) and note when a small base, denominator distortion, or sign flip (e.g., negative-to-positive earnings) makes the percentage misleading. Use `NM` (Not Meaningful) when a ratio or growth rate divides by zero or a negative base where standard conventions apply.
- **Exact `-100%`:** Explicitly note that the line item dropped to zero.

## 6. Alignment & Readability
- Right-align all numeric columns in tables; left-align text labels and period headers.
- Keep decimal precision uniform within a column so decimal points align vertically.
- Use concise, human-readable labels in presentation outputs (strip programmatic prefixes like `growth` or snake/camelCase formatting).

## 7. Timestamps
- All timestamps are timezone-aware UTC  
