# 🛡️ GateCheck: API Access Control Checker

**GateCheck finds every API route that is missing a sign-in or permission check, proves which ones are actually exploitable, and blocks new ones in the pull request before they reach production.**

Broken access control is #1 in the OWASP Top 10, and BOLA (one user reading another user's records) is #1 in the OWASP API Security Top 10 (2023). Pattern scanners miss it because a missing check *looks like normal code*. GateCheck models **who can call what**, then proves it.

```
 Source code ─▶ ① Route discovery ─▶ ② Rules engine ─▶ ③ AI reviewer ─▶ ④ Exploit verifier ─▶ ⑤ Outputs
                FastAPI · Flask ·      6 access-control     Claude explains,     replays requests as       Dashboard · PR comment
                Express (AST/tokens)   rules + org config    rates & drafts fix   anon / user A / user B    SARIF · CI gate
```

| Rule | Detects | OWASP API 2023 |
|---|---|---|
| GC001 | Route has no authentication | API2 Broken Authentication |
| GC002 | Admin / destructive action without a role check | API5 Broken Function Level Authorization |
| GC003 | Object ID in URL without an ownership check (BOLA/IDOR) | API1 Broken Object Level Authorization |
| GC004 | Sibling routes protected inconsistently (GET checks ownership, PUT doesn't) | API1 |
| GC005 | Debug / internal endpoint exposed | API8 Security Misconfiguration |
| GC006 | Service relies only on the API gateway for auth | API8 |

## Quick start (5 minutes)

For every command needed to run the app and the dashboard, and a map of where the dashboard UI lives, see **[GETTING_STARTED.md](GETTING_STARTED.md)**.

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev,ai]"
./scripts/demo.sh          # starts the vulnerable ShopNest API, scans, verifies, opens http://127.0.0.1:8700
```

Or step by step:

```bash
uvicorn sample_app.shopnest.main:app --port 8011 &     # the API under test (local only)
gatecheck scan .                                       # static scan + review -> gatecheck-report.json
gatecheck verify                                       # prove exploitability against 127.0.0.1:8011
gatecheck serve                                        # dashboard on http://127.0.0.1:8700
pytest -q                                              # 22 tests
```

Expected result on the bundled demo: **16 routes, 8 findings, 7 proven exploitable, 1 correctly marked "not reproduced" (a false positive the verifier filters out), 1 suppressed with a reviewed reason.**

### AI review (optional)
Set `ANTHROPIC_API_KEY` (or sign in with `ant auth login`) and run `gatecheck scan . --ai claude`. GateCheck sends **only the flagged handler and route facts** to Claude (`claude-opus-5-5`, configurable in `.gatecheck.yml`) and gets back a structured verdict, data-sensitivity rating, plain-English explanation and a minimal fix in your project's own conventions. Results are cached in `.gatecheck/ai-cache.json`. Server-side refusal fallback is enabled (`fallbacks: "default"`). Without a key, or with `--ai template`, built-in guidance is used and **no code leaves the machine**.

## Use it in CI

The workflow in [.github/workflows/gatecheck.yml](.github/workflows/gatecheck.yml) runs tests, scans, verifies against a throw-away instance of the API inside the runner, posts a PR comment listing **only new** issues, uploads SARIF to GitHub code scanning, and fails the build on new high/critical findings. Other repositories can use the composite action:

```yaml
- uses: <your-org>/gatecheck@main
  with:
    fail-on: high
    anthropic-api-key: ${{ secrets.ANTHROPIC_API_KEY }}   # optional
```

Accept today's findings so the gate only blocks *new* ones: `gatecheck baseline --out .gatecheck/baseline.json`.

## Configure for your organisation

Everything organisation-specific lives in [.gatecheck.yml](.gatecheck.yml): the names of your auth dependencies/decorators/middleware, role checks, ownership helpers, public routes, and the verification target. Suppress a reviewed false positive inline:

```python
# gatecheck: ignore[GC001] Public product catalogue - reviewed by security team
@router.get("/products")
```

## Safety by design
* The verifier only contacts hosts in `verify.allowed_hosts` and only methods in `verify.allow_methods` (GET-only by default). It refuses anything else, so it can't be pointed at production by accident.
* Mutating probes use sacrificial `write_fixtures`; secrets in captured responses are masked.
* The dashboard binds to `127.0.0.1`; the scanner never executes the scanned code.

## Project layout
```
gatecheck/            scanner package (parsers/, rules.py, ai_reviewer.py, verifier.py, reporters.py, cli.py, server.py, dashboard/)
sample_app/shopnest/  deliberately vulnerable FastAPI demo API (answer key in sample_app/README.md)
examples/             Flask and Express snippets for multi-framework scanning
tests/                pytest suite (static + dynamic)
docs/                 TOOLS.md, UI_UX.md, DEMO_SCRIPT.md
action.yml            reusable GitHub Action
```

## Roadmap
OpenAPI import (any language) · Java/Spring and Django parsers · auto-fix pull requests · Slack/Teams alerts · trend history · multi-tenant org-id checks.
