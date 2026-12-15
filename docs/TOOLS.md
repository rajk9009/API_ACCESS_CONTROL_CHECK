# Tools required

## To build and run GateCheck

| Tool | Version | Why | Required? |
|---|---|---|---|
| Python | 3.10+ (tested on 3.14) | Scanner, verifier, dashboard server | Yes |
| pip + venv | bundled with Python | Install dependencies in isolation | Yes |
| Git | any recent | Version control | Yes |
| GitHub account + `gh` CLI | gh 2.x | Host the repo, PR demo, Actions CI | Yes (for the CI/PR demo) |
| A modern browser | Chrome / Edge / Safari / Firefox | Dashboard | Yes |
| Anthropic API key | n/a | AI explanations and fixes (`--ai claude`) | Optional |
| VS Code or PyCharm | any | Editing | Recommended |
| Node.js | 18+ | Only if you extend the Express parser with a real JS AST (Babel / tree-sitter) | Optional |

## Python libraries (installed by `pip install -e ".[dev,ai]"`)

| Library | Used for |
|---|---|
| `ast` (stdlib) | Parsing FastAPI / Flask source without executing it |
| `fastapi`, `uvicorn` | Dashboard API server, and the ShopNest demo app |
| `httpx` | Dynamic verifier HTTP client |
| `pyyaml` | `.gatecheck.yml` configuration |
| `rich` | Readable terminal tables for the demo |
| `pydantic` | Structured AI review schema |
| `anthropic` | Claude API client (`[ai]` extra) |
| `pytest` | Test suite (`[dev]` extra) |

The dashboard is plain HTML/CSS/JavaScript with **no build step and no CDN dependencies**, so it works offline on conference Wi-Fi.

## GitHub features used

| Feature | Purpose | Cost |
|---|---|---|
| GitHub Actions | Run tests + the GateCheck gate on every PR | Free minutes on public repos; included quota on private |
| PR comments via `gh` | Show new findings to the developer | Free |
| Code scanning (SARIF upload) | Findings in the Security tab and inline on the diff | Free on public repos; needs GitHub Advanced Security on private repos (the step is `continue-on-error`) |
| Repository secret `ANTHROPIC_API_KEY` | Enable AI review in CI | Optional |

## Team tooling for the hackathon

* **Planning:** a GitHub Project board (To do / Doing / Done) with one issue per item in the 48-hour plan.
* **Design:** the dashboard itself is the design. Use Figma only if you want slide mock-ups.
* **Slides:** Google Slides / PowerPoint / Keynote. Record the backup demo video with QuickTime or OBS.
* **Communication:** one Slack/Teams channel; post the dashboard URL and the PR link there.
