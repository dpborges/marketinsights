
In FastAPI, follow standard **PEP 8** Python conventions inside your codebase, and handle **camelCase** only at the **JSON serialization boundary** (via Pydantic aliases) when external API consumers expect it.

### Quick Reference

| Element | Convention | Example |
| --- | --- | --- |
| **Class names** (routers, services, deps, Pydantic models) | **PascalCase** (`UpperCamelCase`) | `RiskRewardRequest`, `TradeEvaluator` |
| **Method / function names** (route handlers, helpers) | **snake_case** | `calculate_risk_reward()`, `get_quote()` |
| **Class & model attributes** (Python fields) | **snake_case** | `entry_price`, `stop_loss`, `risk_reward_ratio` |
| **JSON wire format** (request/response payloads) | **snake_case** (default) or **camelCase** (aliased) | `entryPrice`, `stopLoss` (if required by client) |

---

### Details by Layer

* **Class names (`PascalCase`):** Applies to Pydantic `BaseModel` schemas, SQLAlchemy/SQLModel entities, service classes, and custom dependency classes. Keep suffixes consistent (e.g., `Create`, `Response`, `Query` or `Request`/`Result`).
* **Method & function names (`snake_case`):** Applies to `async def` / `def` endpoint handlers, service methods, and `Depends()` callables.
* **Class attributes & Pydantic fields (`snake_case`):** Keep internal Python attributes in `snake_case` so service code, type checkers, and linters (like Ruff) stay idiomatic.
* **Schemas (Pydantic models):** Use **PascalCase** for the model class name and **snake_case** for field names. If your REST API contract must emit or accept `camelCase` JSON, configure aliases in Pydantic v2 rather than renaming your Python fields:

```python
from pydantic import BaseModel, ConfigDict
from pydantic.alias_generators import to_camel


class RiskRewardRequest(BaseModel):
    model_config = ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,  # allow snake_case internally or in tests
    )

    entry_price: float
    stop_loss: float
    target_price: float

```

### Practical Notes for APIs

* **Avoid `camelCase` for class names** (e.g., `riskRewardRequest`): in Python, lower camelCase looks like an instance or function.
* **Route paths & query params:** Keep URL segments in `kebab-case` (e.g., `/risk-reward/calculate`) and query parameters in `snake_case` (or aliased if your OpenAPI contract mandates `camelCase`).
* **Serialization consistency:** If using `alias_generator=to_camel` for responses, decide upfront whether to serialize by alias (`by_alias=True`) across all endpoints so clients don't get mixed casings.

---

### Project decisions (applied 2026-12-18)

* **One casing on the wire: camelCase.** Every API response uses camelCase keys. Python fields stay snake_case; models get camelCase via `alias_generator=to_camel` (or explicit `Field(alias=...)`, as in `mi_api/schemas/sector.py`).
* **Serialize by alias everywhere.** Aliased models set `serialize_by_alias=True` and `populate_by_name=True`, so `model_dump()` in the SDK and FastAPI responses produce the same camelCase keys, and code/tests may construct models with snake_case names. Pattern: `CalculationModel` (`mi_sdk/domain/models/stop_loss.py`), `RiskRewardModel` (`risk_reward.py`), `AnalystModel` (`mi_api/schemas/analyst.py`).
* **Values are not names.** Enum/Literal values (`"strongBuy"`, `"very low"`, `"SHORT"`, `"strong_established_leader"`) are data and keep their existing spelling.
* **Contract changes made when adopting this rule:** `/calculation/risk-reward` switched from snake_case to camelCase keys (`currentPrice`, `riskRewardRatio`, `riskLevel`, …); `/sector/leadership` `interpretation.supports_entry` became `supportsEntry`. `/stop-loss` and `/analyst/*` JSON was unchanged (only Python field names were renamed).
* **Known exception:** the legacy SDK model `mi_sdk/domain/models/sector_performance.py` (CLI only, no API route) still uses snake_case keys.
