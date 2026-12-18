## This a request to add a method get_risk_reward to Calculation domain service SDK and API layer
**Context:**
- Architecture:       .claude/CLAUDE.md
- SDK Design:         docs/sdk/architecture.md
- FMP Provider Directory: src/mi_sdk/providers/fmp
- SDK Directory       src/mi_sdk/services
- FASTAPI Directory:  src/mi_api
- FASTAPI Router:     company.py

There is no endpoint available from FMP provider that returns risk reward. We will add an SDK service to calculate risk_reward and make it available to FastAPI.

**These are SDK changes needed**

- Add the method get_risk_reward to mi_sdk/services/calculation_service.py SDK
-  Use the existing SDK services to calculate the risk reward.
- Use the company_service.py  get_price_quote to obtain current price
- Use the calculation_service.py  get_stop_loss to obtain stop_loss price
- Use the analyst_service.py get_targets to obtain medium price target.

**Business Logic**

Below is sample risk_reward logic
```python
def risk_reward(price: float, target: float, stop: float) -> dict:
risk = price - stop # loss if the stop is hit
reward = target - price # gain if the target is hit
if risk <= 0:
raise ValueError("stop must be below current price for a long position")
return {
"risk": risk,
"reward": reward,
"reward_to_risk": reward / risk, # e.g. 2.5 means 2.5:1
"upside_pct": reward / price * 100,
"downside_pct": risk / price * 100,
}
# price from FMP /stable/quote, target from /stable/price-target-consensus
rr = risk_reward(price=180.0, target=210.0, stop=170.0) # 3.0:1
```

In the JSON response show the risk reward ratio itself as risk_reward_ratio and  rank the risk_level as show risk level as ,’very low’, ‘low’, ‘medium’, ‘high’, ‘very high’ 

**Changes top FastAPI mi_sdk layer**

Add  the route /risk-reward to the mi_api/routers/calculation.py which calls the get_risk_reward method in mi_sdk/services/calculation_service.py SDK

I would like to add a method to the fmp_comany.py provider called get_price_quote.

Use the same cache policy as company get_price_quote service.
