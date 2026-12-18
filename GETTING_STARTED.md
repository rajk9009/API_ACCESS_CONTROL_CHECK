# Getting started: run GateCheck and its dashboard

This guide lists every command needed to run GateCheck on your machine, plus a map of where the dashboard UI lives in the code. All commands run from the repository root (the folder that contains `pyproject.toml`). They're written for macOS or Linux with zsh or bash.

## What runs where

GateCheck runs as two separate local servers:

| What | Port | URL | Started with |
|---|---|---|---|
| **ShopNest demo API**: a deliberately vulnerable app for GateCheck to test | 8011 | http://127.0.0.1:8011/docs | `uvicorn sample_app.shopnest.main:app --port 8011` |
| **GateCheck dashboard**: the GateCheck UI | 8700 | http://127.0.0.1:8700 | `gatecheck serve` |
| **ReportHub v1 / v2**: the QA demo API, two builds (section 10) | 8021 / 8022 | http://127.0.0.1:8021/docs | `uvicorn sample_app.reporthub.main:app_v1 --port 8021` |

Opening http://127.0.0.1:8011/ shows `{"detail":"Not Found"}`. That's expected, because the demo API has no home page. Use `/docs` to browse its endpoints, or open the dashboard on port 8700.

## 1. One-time setup

You need Python 3.10 or newer.

```bash
python3 -m venv venv
```
```bash
source venv/bin/activate
```
```bash
pip install -e ".[dev]"
```

This installs GateCheck in editable mode, so code changes take effect without reinstalling. It also adds the `gatecheck` command to the virtual environment. To use the optional Claude AI review (section 6), install with `pip install -e ".[dev,ai]"` instead.

Check that it worked:

```bash
gatecheck --version
```

`command not found: gatecheck` means the virtual environment isn't active in this terminal. Run `source venv/bin/activate` and try again.

## 2. Start the demo API (terminal 1)

```bash
source venv/bin/activate
```
```bash
uvicorn sample_app.shopnest.main:app --port 8011
```

Leave this terminal running. To check it's up, open http://127.0.0.1:8011/health. It should return `{"status":"ok"}`.

## 3. Scan, verify and open the dashboard (terminal 2)

Open a second terminal in the same folder:

```bash
source venv/bin/activate
```

**Static scan.** Reads the code and writes `gatecheck-report.json`:
```bash
gatecheck scan . --ai template
```
On the `main` branch you should see **17 routes, 8 findings (4 critical, 4 high), 1 suppressed**. The 17th route is the order receipt endpoint merged from the PR demo; it is protected, so it adds no finding. A branch that adds endpoints shows more.

**Prove the findings.** Optional; you can also click **Verify all** in the dashboard:
```bash
gatecheck verify
```
You should see **7 confirmed, 1 not reproduced**. The tracking endpoint is a false positive, and the verifier rules it out.

**Start the dashboard:**
```bash
gatecheck serve --ai template
```

Open **http://127.0.0.1:8700**. Stop either server with **Ctrl+C**.

### Shortcut: everything in one command

Instead of sections 2 and 3, you can run a single script. It starts the demo API, scans, verifies and serves the dashboard, and stops the API when you press Ctrl+C:

```bash
PY=venv/bin/python GATECHECK_AI=template ./scripts/demo.sh
```

## 4. Using the dashboard

| Screen | What it shows |
|---|---|
| **Overview** | Risk banner, counts by severity, top risks and OWASP API Top 10 coverage |
| **Access matrix** | Each route against anonymous, another user, and role checks. Solid red means proven exploitable. |
| **Findings** | A filterable list. Click a row to open the detail drawer: the problem, evidence, the request that proves it, and the fix. |
| **Settings** | The active configuration from `.gatecheck.yml` (read-only) |

Header buttons:
- **Rescan:** runs the static scan again. Verification results are kept for findings that still exist.
- **Verify all:** replays requests against the demo API, which must be running.
- **Export:** downloads SARIF or a Markdown report.
- **◐:** switches between light and dark mode.

## 5. Tests

```bash
pytest -q
```
Expected result: **29 passed** (7 of them cover GateCheck QA).

## 6. Optional: AI with Claude or GPT

Without a key, GateCheck uses built-in explanations and no code leaves your machine. With a key, an AI writes the explanation and fix for each finding (code scan) and reads the user stories (GateCheck QA). You can use **Anthropic (Claude)** or **OpenAI (GPT)**.

**Step 1: install the SDK for your provider**

```bash
pip install -e ".[dev,ai]"
```
```bash
pip install -e ".[dev,openai]"
```
(The first is Claude, the second is GPT. Install both if you want to switch.)

**Step 2: give GateCheck the key.** Copy the example file and fill in the key. `.env` is git-ignored and loaded automatically when GateCheck starts.

```bash
cp .env.example .env
```

Or export it in your terminal instead:

```bash
export OPENAI_API_KEY="your-openai-key"
```
```bash
export ANTHROPIC_API_KEY="your-anthropic-key"
```

For Claude you can skip the key and sign in once with `ant auth login`.

**Step 3: choose the provider.** Any one of these, strongest first:

| How | Example |
|---|---|
| Command-line flag | `gatecheck scan . --ai openai` or `--ai claude` (also `gatecheck qa plan --ai openai`) |
| Environment variable / `.env` | `GATECHECK_AI_PROVIDER=openai` |
| Config file | `ai: provider: openai` in `.gatecheck.yml` (code scan) and `qa/reporthub/qa.yml` (QA) |

With `--ai auto` (the default), GateCheck uses the preferred provider if its key is set, otherwise the other one, otherwise built-in guidance.

**Step 4: check what will be used.** This shows the provider, model and whether each key is set (never the key itself):

```bash
gatecheck ai-status
```

Then run as usual, for example `gatecheck scan . && gatecheck serve`. The dashboard's Settings screen shows the same status.

**Settings in `.gatecheck.yml` / `qa.yml`:**

```yaml
ai:
  provider: anthropic            # or openai
  anthropic:
    model: claude-opus-5-5
    effort: medium
    api_key_env: ANTHROPIC_API_KEY   # the NAME of the variable holding the key
  openai:
    model: gpt-6.2-sol
    api_key_env: OPENAI_API_KEY
    base_url: ""                     # optional: Azure OpenAI or another OpenAI-compatible gateway
```

- **Never put a key in these files.** They only name the variable that holds it, and the repository is public.
- **What's sent:** for the code scan, only the flagged handler's code and its route details; for QA, only `requirements.md`, the role names and the API action names. Never the whole repository.
- **Cache:** responses are cached in `.gatecheck/ai-cache.json` (QA: `qa/reporthub/.ai-cache.json`), per provider and model.
- **If a call fails or is refused,** GateCheck falls back to built-in guidance and says so; run `gatecheck ai-status` to see why.
- The `--ai` option takes `auto`, `claude`, `openai`, `template` (QA: `heuristic`) or `off`.

## 7. Other useful commands

| Command | Purpose |
|---|---|
| `gatecheck scan . --sarif gatecheck.sarif --markdown gatecheck-pr.md` | Also write SARIF and a Markdown summary |
| `gatecheck scan . --baseline .gatecheck/baseline.json --new-only --fail-on high` | The CI gate: exits 1 only for **new** high or critical findings |
| `gatecheck baseline --out .gatecheck/baseline.json` | Accept the current findings, so CI flags only new ones |
| `gatecheck verify --finding <id>` | Prove one finding |
| `gatecheck serve --port 8800` | Run the dashboard on a different port |
| `gatecheck scan examples/flask_legacy --ai template` | Scan the Flask example (static only) |
| `gatecheck <command> --help` | List every option |

## 8. GitHub Actions (pull request check)

[.github/workflows/gatecheck.yml](.github/workflows/gatecheck.yml) runs on every push and pull request. Nothing needs to run locally. It does the following:
1. Runs the tests.
2. Starts the demo API inside the runner.
3. Scans and verifies.
4. Comments on the PR, listing only **new** issues.
5. Uploads SARIF to code scanning.
6. Fails the `access-control-gate` check on new high or critical findings.

To block merges, add `access-control-gate` as a required status check under **Settings → Branches**. The demo walk-through is in [docs/DEMO_SCRIPT.md](docs/DEMO_SCRIPT.md).

## 9. Where the dashboard UI lives

The dashboard is a single page in plain HTML, CSS and JavaScript, with no build step. Edit a file and refresh the browser; restart `gatecheck serve` only if you change `server.py`.

```
gatecheck/
├── server.py              # Dashboard backend (FastAPI): serves the UI and its JSON API
└── dashboard/
    ├── index.html         # Page shell: header buttons, side navigation, finding drawer, toast
    ├── styles.css         # All styling: light/dark themes, severity colours, matrix, drawer, mobile layout
    └── app.js             # All UI logic: fetches the API, renders each screen
```

### `gatecheck/dashboard/app.js`

| Function | Renders |
|---|---|
| `api()` | Wrapper around `fetch` for the backend calls listed below |
| `renderChrome()` | Header: project name, scan time, finding count |
| `viewOverview()` | Overview screen |
| `viewMatrix()` | Access matrix screen (`cellFor()` decides each cell) |
| `viewFindings()` | Findings list and filters |
| `viewSettings()` | Settings screen |
| `openDrawer()` / `closeDrawer()` | Finding detail drawer |
| `render()` | Hash router. `#/overview`, `#/matrix`, `#/findings` and `#/settings` choose the view. |

### `gatecheck/server.py`: the API the UI calls

| Endpoint | Used for |
|---|---|
| `GET /` | Serves `dashboard/index.html` (`/static/...` serves the CSS and JS) |
| `GET /api/report` | Loads `gatecheck-report.json` |
| `GET /api/settings` | Settings screen |
| `POST /api/scan` | **Rescan** button |
| `POST /api/findings/{id}/verify` | **Verify** button in the drawer |
| `POST /api/verify-all` | **Verify all** button |
| `GET /api/export/sarif`, `GET /api/export/markdown` | **Export** menu |

**Data flow:** `gatecheck scan` writes `gatecheck-report.json`. `gatecheck serve` reads it, the browser fetches it through `/api/report`, and Rescan or Verify write the updated report back to the same file.

### Rest of the project

| Path | Contents |
|---|---|
| `gatecheck/cli.py` | `gatecheck` command: `scan`, `verify`, `baseline`, `serve` |
| `gatecheck/parsers/` | Route discovery for FastAPI, Flask and Express |
| `gatecheck/rules.py` | The six access-control rules (GC001–GC006) |
| `gatecheck/verifier.py` | Replays requests as anonymous, user A, user B and admin |
| `gatecheck/ai_reviewer.py` | Claude review and the built-in template explanations |
| `gatecheck/reporters.py` | JSON, SARIF, Markdown and console output |
| `gatecheck/config.py`, `.gatecheck.yml` | Defaults and this project's configuration (auth helpers, demo identities, verify target) |
| `sample_app/shopnest/` | The vulnerable demo API. `sample_app/README.md` lists the planted flaws. |
| `.gatecheck/baseline.json` | Accepted findings, so CI flags only new ones |
| `docs/` | `UI_UX.md` (dashboard design), `DEMO_SCRIPT.md` (pitch), `TOOLS.md` (tools used) |

## 10. GateCheck QA: security testing from user stories

GateCheck QA reads user stories, roles and the API spec, then tests an isolated QA build. The demo project is in `qa/reporthub/`:

| File | What it is |
|---|---|
| `requirements.md` | User stories with acceptance criteria (one is deliberately vague) |
| `roles.yml` | Roles and the tenant (organization) field |
| `openapi.json` | The API spec, exported from ReportHub |
| `qa.yml` | Builds under test, allowed hosts, test users, reset endpoint, Jira project key |
| `review.json` | QA's approvals and answers (created on first review; commit it) |
| `runs/`, `plan.json` | Run results and the generated plan (git-ignored) |

### Start the two builds (terminals 1 and 2)

```bash
source venv/bin/activate
uvicorn sample_app.reporthub.main:app_v1 --port 8021
```

```bash
source venv/bin/activate
uvicorn sample_app.reporthub.main:app_v2 --port 8022
```

### Run the pipeline (terminal 3)

```bash
gatecheck qa plan                    # stories -> rules + questions -> test cases (Claude or GPT if a key is set, else built-in reader)
gatecheck qa questions               # unclear criteria and their answer options
gatecheck qa answer Q-01 0           # "No: the approver must not be the author" -> adds a self-approval test
gatecheck qa answer Q-02 0
gatecheck qa answer Q-03 0
gatecheck qa approve --all           # or approve / reject case by case in the dashboard
gatecheck qa run --build v1
gatecheck qa run --build v2
gatecheck qa compare v1 v2           # fixed / regressed / still failing
gatecheck qa coverage --run v2       # rule and endpoint gaps, role x action matrix
gatecheck qa defects --run v2        # Jira-ready Markdown + create-issue JSON in qa/reporthub/runs/v2-defects/
gatecheck qa ci-summary --run v2 --against v1 --fail-on new   # CI gate: exit 1 only on new failures
```

All commands default to `--project qa/reporthub`. Then open the screens with `gatecheck serve` and go to http://127.0.0.1:8700/qa (or **Security QA** in the left menu).

Shortcut that does all of the above on a scratch copy and opens the dashboard:

```bash
PY=venv/bin/python ./scripts/qa_demo.sh
```

### QA screens

| Screen | What it shows |
|---|---|
| ① Requirements | Each story with the rules read from it, and the open questions with answer buttons |
| ② Review queue | Generated cases with filters; approve or reject, click a row for its steps |
| ③ Runs | Run a build; results with masked request/response evidence per step |
| ④ Compare builds | Fixed, regressed, still failing between two runs |
| ⑤ Coverage | Role × action matrix, rule coverage, endpoint gaps, open questions |
| ⑥ Defects & CI | Jira-ready defects (copy or download JSON) and the CI summary |

UI files: `gatecheck/dashboard/qa.html`, `gatecheck/dashboard/qa.js`. API: `gatecheck/qa/routes.py` (all under `/api/qa/`).

### Safety

- Only hosts in `allowed_hosts` in `qa.yml` are contacted, so production is never tested.
- Test data is reset before every case through `/__qa/reset`, which exists only in QA builds.
- Tokens are never stored; request and response bodies in evidence are masked.
- Defects are written to files. GateCheck never files them in Jira itself.
- The AI reader (Claude or GPT, see section 6) sends only `requirements.md`, the role names and the API action names. With no AI key, or with `--ai off`, nothing leaves the machine.

## Troubleshooting

| Problem | Fix |
|---|---|
| `command not found: gatecheck` | Run `source venv/bin/activate`, then `pip install -e ".[dev]"` |
| Dashboard says no report found | Run `gatecheck scan . --ai template` first, from the repository root |
| Verify shows **error** | The demo API isn't running. Start it (section 2). |
| `address already in use` | Something else is on that port. Use `--port` with a free one. For the demo API, also update `verify.base_url` in `.gatecheck.yml`. |
| `{"detail":"Not Found"}` on port 8011 | Normal: that's the demo API. The dashboard is on port 8700. |

**Safety:** the verifier only contacts the hosts in `verify.allowed_hosts` in `.gatecheck.yml` (127.0.0.1 and localhost). Never point `verify.base_url` at a production system.
