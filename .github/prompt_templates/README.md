# Prompt templates

Reusable prompts for building features in Market Insights with Claude Code. A template is a starting point: copy it, fill it in, then run the copy. Never edit a template in place.

## Build a new service: template

**File:** `three-layer-templates/build-service-SERVICENAME-template.md`

Use it for a **brand-new service** with its own business logic and possibly its own settings, like stop-loss (`GET /api/v1/calculation/stop-loss`). It builds all layers in one pass: FMP provider (if needed), SDK business logic, Redis cache policy, FastAPI route, and tests. Stop-loss is the reference implementation.

1. Copy the template into the prompts folder:
   ```bash
   mkdir -p .github/prompts/<domain>
   cp .github/prompt_templates/three-layer-templates/build-service-SERVICENAME-template.md \
      .github/prompts/<domain>/build-<service-name>-v1.md
   ```
2. In the copy, fill in every `<...>` in **Service Config** and write the **Business Logic** section: formulas, edge cases, and ideally one worked example. The `/* */` comments can stay; the run removes them first.
3. In Claude Code:
   ```
   run .github/prompts/<domain>/build-<service-name>-v1.md
   ```
   Claude checks for unfilled placeholders and stops if any are left. Otherwise it builds every layer, runs the tests, ruff and mypy, and reports back. It doesn't commit.

The `-v1` suffix lets you keep revised versions (`-v2`) next to the first.

## Add a method to an existing domain: `/add-stack-method` skill

**File:** `.claude/skills/add-stack-method/SKILL.md` (no copying needed)

Use it to **expose one more FMP call** in a domain that already exists, such as a new company endpoint that mostly passes data through. Call it directly in Claude Code:

```
/add-stack-method company get_key_metrics "annual key metrics for a symbol"
```

Or ask in plain language ("add a key-metrics endpoint for companies, end to end"); Claude picks up the skill on its own. If you leave out arguments, it asks for the domain, method, FMP endpoint and route.

## Which one to use

| You want to… | Use |
|---|---|
| Add a new calculation or service with its own logic, settings or cache policy | Template |
| Expose one more FMP call in a domain that already exists | `/add-stack-method` |

If you're not sure, start with the skill. When the logic turns out to need its own calculation module or settings, it points you to the template.

## Related

- Caching rules for every service: `.claude/rules/caching.md`; cache build spec and policy table: `.github/prompts/cache/build-redis-cache-v1.md`.
- API layer rules: `.claude/rules/fastapi.md`. Price and timestamp rules: `.claude/rules/market-data.md`.
- Run an FMP adapter method against the live API: `/fmp-adapter-run <domain> <method> <args>`.
