---
name: fmp-adapter-run
description: Manually run an FMP provider adapter method against the live FMP API and capture its output to a log file for visual review. Use after creating or modifying a method in src/mi_sdk/providers/fmp/fmp_<domain>.py, or when the user types /fmp-adapter-run [domain] [method] [args...] (e.g. /fmp-adapter-run company get_profile AAPL).
---

# Run an FMP adapter manually

Arguments (all optional): `<domain> <method> <args...>`, e.g. `company get_historical_pricing NVDA 2026-03-01 2026-09-28`.

## 1. Resolve the target
- If args were given, use them. `<domain>` maps to `src/mi_sdk/providers/fmp/fmp_<domain>.py` and runner `fmp_<domain>_run.py`. (The sector/historical-prices adapter is `fmp_adapter.py` → domain `adapter`.)
- Otherwise infer domain and method(s) from adapter files edited in this session, or from `git diff --name-only` / `git status` under `src/mi_sdk/providers/fmp/`. If still ambiguous, list the runners and ask.

## 2. Sync the runner with the adapter
- List the adapter's public `async def` methods and compare against the runner's `METHODS` dict, interactive prompts, and argument-form parsing.
- If anything is missing or stale, update the runner. Reference pattern: `fmp_company_run.py` —
  - `METHODS = {name: "description; parameters: ... (e.g. ...)"}` at top
  - `main(argv: Sequence[str] | None = None) -> int`; no args → print METHODS, prompt for method, then prompt for each parameter showing an example
  - args given → `<method> <param...>`, validate count
  - success prints JSON `{"data": ..., "error": {}}`; errors print `{"data": null, "error": {...}}`; exit 0 ok / 1 expected error / 2 unexpected
  - header comment with exact PowerShell and Git Bash run commands
- Don't refactor unrelated runners.

## 3. Run non-interactively and log
Claude's shell has no stdin, so always use the argument form. From the repo root (Bash tool / Git Bash):

```bash
mkdir -p logs/adapter-runs
LOG="logs/adapter-runs/<domain>_<method>_$(date +%Y%m%d-%H%M%S).json"
PYTHONPATH=src ./.venv/Scripts/python.exe -m mi_sdk.providers.fmp.fmp_<domain>_run <method> <args...> > "$LOG" 2>&1; echo "exit=$?"
```

- With no args, use the example values from that method's `METHODS` description.
- One live call per method unless the user asks for more — each call counts against the FMP quota.
- If a runner rejects all args as unexpected, read its `main()` for the accepted form before retrying.

## 4. Report
- Exit code and the log file path (so the user can open it in the editor).
- Short summary: success/error, record count, top-level keys, first record trimmed to a few fields — or the error envelope (message, error_code, status_code, retryable).
- Flag anything suspicious: empty list, nulls in key fields, error payload with HTTP 200, unexpected shape vs. the adapter Protocol in `src/mi_sdk/interfaces/adapters.py`.
- Never print the API key or full request URLs.

## 5. Hand-off
Give the user the exact interactive commands to run themselves:

```powershell
$env:PYTHONPATH = 'src'; ./.venv/Scripts/python.exe -m mi_sdk.providers.fmp.fmp_<domain>_run
```
```bash
PYTHONPATH=src ./.venv/Scripts/python.exe -m mi_sdk.providers.fmp.fmp_<domain>_run
```
