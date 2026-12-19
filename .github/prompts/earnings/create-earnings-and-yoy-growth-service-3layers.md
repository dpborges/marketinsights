Create or Modify a service 

**Context**

- fmp providers:  	/src/mi_sdk/providers/fmp
- Exceptions:		.github/prompts/exception_management/exception_management.md
- Sdk services:		/src/mi_sdk/services
- API router		/src/mi_api/routers

## Provider layer
- Goal: create new  FMP domain specific adapter  and create new method in new adapter

- Domain name:  earnings
- Method name:  get_quarterly_earnings

Use following FMP URL when method is called: 

https://financialmodelingprep.com/stable/income-statement-growth?symbol=<Symbol>&period=quarter&limit=QUARTERS&apikey=<API-KEY> 

>>Instruction: specify parameters and any default values
- Parameters available on method: period, limit
- Provide default values for given parameter:  period=quarter, limit=8

When creating a  new FMP provider domain adapter,  create a new file in the ‘fmp providers’ folder listed in the context section.  Use filename format fmp_<domain-name-in>.py.

If you add a method to an existing FMP provider domain,  look up file  fmp_<domain-name>.py in  ‘fmp providers’ folder listed in the context section, where <domain-name> is the domain name.

## SDK layer
>>Instruction: select the SDK  goal to achieve
- Goal: create new  SDK service and create new method in the SDK service

**Instructions for first method**
>>Instruction: enter service name and method name
- Service name:  earnings
- Method name:  get_quarterly_earnings_growth

>>Instruction: specify parameters and any default values
- Parameters available on method: symbols, period, limit, fields
- Provide default values for given parameter:  period=quarter limit=4 fields=headline

Allow the symbols parameter to accept from 1 to 10 symbols per request. Underneath the covers, the SDK will call the provider up to 10 times in parallel.

>>Instruction: specify which optional implementation options you would like and delete ones you do not need

**Implement field query parameters**
The provider is returning a large set of fields in the JSON response. I would like to designate a set of fields as anchor fields, which would always appear in the response and  I would like to add a fields parameter to designate which fields I would like to appear in response. The fields parameter can accept a named set of fields from the payload. The anchor fields and fieldnames that can be provided as values, similar to what is shown below. For example, fields=headline  or fields=margins_and_costs. If fields=all, returns all the fields are shown under the defined field group.  All responses will include the Anchor fields.

```json
ANCHOR_FIELDS = [
    "symbol",
    "date",
    "fiscalYear",
    "period",
    “limit”,
    "reportedCurrency",
]

GROWTH_FIELD_GROUPS = {
    "headline": [
        "growthRevenue",
        "growthGrossProfit",
        "growthOperatingIncome",
        "growthEBITDA",
        "growthNetIncome",
        "growthEPSDiluted",
        "growthGrossProfitRatio",
    ],
    "margins_and_costs": [
        "growthGrossProfitRatio",
        "growthCostOfRevenue",
        "growthOperatingExpenses",
        "growthCostAndExpenses",
        "growthDepreciationAndAmortization",
    ],
    "opex_drivers": [
        "growthResearchAndDevelopmentExpenses",
        "growthSellingAndMarketingExpenses",
        "growthGeneralAndAdministrativeExpenses",
        "growthOtherExpenses",
    ],
    "profitability_and_tax": [
        "growthEBIT",
        "growthEBITDA",
        "growthOperatingIncome",
        "growthIncomeBeforeTax",
        "growthIncomeTaxExpense",
        "growthNetIncome",
    ],
    "per_share_and_dilution": [
        "growthEPS",
        "growthEPSDiluted",
        "growthWeightedAverageShsOut",
        "growthWeightedAverageShsOutDil",
    ],
    "non_operating_and_adjustments": [
        "growthInterestIncome",
        "growthInterestExpense",
        "growthNetInterestIncome",
        "growthNonOperatingIncomeExcludingInterest",
        "growthTotalOtherIncomeExpensesNet",
        "growthNetIncomeFromContinuingOperations",
        "growthNetIncomeFromDiscontinuedOperations",
        "growthOtherAdjustmentsToNetIncome",
        "growthNetIncomeDeductions",
    ],
}
```

**Instructions for second method**
>>Instruction: enter service name and method name
- Service name:  earnings
- Method name:  get_yoy_growth_score

>>Instruction: specify parameters and any default values
- Parameters available on method: symbols, period, limit, fields
- Provide default values for given parameter:  period=quarter limit=8 fields=yoy-growth-score

Allow the symbols parameter to accept from 1 to 10 symbols per request. Underneath the covers, the SDK will call the provider up to 10 times in parallel.

**Implement field query parameters**
The fields parameter can accept a named set of fields from the payload. The anchor fields and fieldnames that can be provided as values are listed below. When fields=yoy-growth-score, the method will return anchor fields and the yoy_growth_score 

```json
ANCHOR_FIELDS = [
    "symbol",
    "date",
    "fiscalYear",
    "period",
    “limit”,
    "reportedCurrency",
    “yoy_growth_score”  /* include this field with anchor fields */
]
```

**Business Rules**
>>Instruction: provide description of business logic to implement in the SDK layer

Use the following to calculate and return a yoy_growth_score using the band name itself (eg. Strong, Flat, Declining, etc)

```python
import math
import requests

API_KEY = "YOUR_FMP_KEY"

KEY_FIELDS = [
    "growthRevenue", "growthGrossProfit", "growthOperatingIncome",
    "growthEBITDA", "growthNetIncome", "growthEPSDiluted", "growthGrossProfitRatio",
]

WEIGHTS = {
    "growthRevenue":          0.30,
    "growthEPSDiluted":       0.20,
    "growthOperatingIncome":  0.15,
    "growthGrossProfit":      0.10,
    "growthEBITDA":           0.10,
    "growthGrossProfitRatio": 0.10,
    "growthNetIncome":        0.05,
}

# (minimum YoY growth, score, label), checked top-down
GROWTH_BANDS = [
    (0.40, 10, "Hypergrowth"),
    (0.25,  9, "Strong"),
    (0.15,  8, "Strong"),
    (0.10,  7, "Double-digit"),
    (0.07,  6, "High single-digit"),
    (0.04,  5, "Mid single-digit"),
    (0.01,  4, "Low single-digit"),
    (-0.01, 3, "Flat"),
    (-0.10, 2, "Declining"),
    (-math.inf, 1, "Contracting"),
]

# Relative change in gross margin, year over year
MARGIN_BANDS = [
    (0.05, 10, "Strong expansion"),
    (0.02,  8, "Expanding"),
    (0.005, 6, "Slightly expanding"),
    (-0.005, 5, "Stable"),
    (-0.02, 4, "Slightly contracting"),
    (-0.05, 2, "Contracting"),
    (-math.inf, 1, "Sharp contraction"),
]

ACCEL_THRESHOLD = 0.03  # 3 percentage points of revenue growth


def fetch_growth(symbol, limit=8):
    url = "https://financialmodelingprep.com/stable/income-statement-growth"
    params = {"symbol": symbol, "period": "quarter", "limit": limit, "apikey": API_KEY}
    r = requests.get(url, params=params, timeout=30)
    r.raise_for_status()
    return r.json()  # newest quarter first


def yoy(rows, field, start=0):
    """Chain 4 quarter-over-quarter rates into a YoY rate. None if unreliable."""
    window = rows[start:start + 4]
    if len(window) < 4:
        return None
    total = 1.0
    for row in window:
        g = row.get(field)
        if g is None or g <= -1:   # missing, or value hit zero or went negative
            return None
        total *= 1 + g
    return total - 1


def band(value, bands):
    for floor, score, label in bands:
        if value >= floor:
            return score, label


def score_growth(symbol):
    rows = fetch_growth(symbol)
    details, weighted, weight_used = {}, 0.0, 0.0

    for field in KEY_FIELDS:
        g = yoy(rows, field)
        if g is None:
            details[field] = ("n/a", None, "Unreliable (negative base or missing)")
            continue
        bands = MARGIN_BANDS if field == "growthGrossProfitRatio" else GROWTH_BANDS
        score, label = band(g, bands)
        details[field] = (f"{g:+.1%}", score, label)
        weighted += score * WEIGHTS[field]
        weight_used += WEIGHTS[field]

    base = weighted / weight_used if weight_used else None

    # Is revenue growth speeding up or slowing down vs. the prior quarter?
    rev_now, rev_prev = yoy(rows, "growthRevenue", 0), yoy(rows, "growthRevenue", 1)
    trend, adj = "Unknown", 0
    if rev_now is not None and rev_prev is not None:
        delta = rev_now - rev_prev
        if delta > ACCEL_THRESHOLD:
            trend, adj = "Accelerating", 1
        elif delta < -ACCEL_THRESHOLD:
            trend, adj = "Decelerating", -1
        else:
            trend = "Steady"

    final = None if base is None else max(1, min(10, round(base + adj, 1)))
    return {"symbol": symbol, "score": final, "trend": trend, "details": details}


if __name__ == "__main__":
    for sym in ["TSM", "MSFT", "MU"]:
        res = score_growth(sym)
        print(f"\n{sym}: growth score {res['score']}/10, revenue trend: {res['trend']}")
        for field, (pct, score, label) in res["details"].items():
            print(f"  {field:<24} {pct:>8}  score {score}  {label}")
```

If the limit parameter is set to a number less than 8, still pass 8 to the provider for purposes of calculating yoy_growth_score, then return the number passed to the SDK. If limit=4 is passed to SDK,  it will call the provider with limit=8, calculate the score and return only 4 quarters to the client.

## API Layer
>>Instruction: provider router name
- Router name: earnings

>>Instruction: specify whether creating new router or updating existing router
- Create an API router in the folder API router folder in the context 
- Update  API router in the folder API router folder in the context 

>>Instruction: provide sample urls to be supported
Supported sample URLs
- /earnings/quarterly?symbols=IBM,ORCL&limit=4
- /earnings/yoy_growth_score?symbols=IBM,ORCL

>>Instruction: provide instructions on rules for processing endpoint
- For sample route 1, default SDK period to quarter, like so, period=quarter
- For sample route 2, default limit to 8, default fields value field=yoy-growth-score, which would also return anchor fields and the yoy-growth-score field
