# ReportHub (QA demo target)

A small, fictional, multi-tenant reporting API used to demonstrate `gatecheck qa`.
All users, passwords and data are made up and live in memory.

| Build | Command | Port |
|---|---|---|
| v1 (planted bugs) | `uvicorn sample_app.reporthub.main:app_v1 --port 8021` | 8021 |
| v2 (approval fixed) | `uvicorn sample_app.reporthub.main:app_v2 --port 8022` | 8022 |

Test users (Org A: `editor_a`, `manager_a`; Org B: `editor_b`, `manager_b`) are listed in
[`qa/reporthub/qa.yml`](../../qa/reporthub/qa.yml).

QA mode (on by default here, `REPORTHUB_QA_MODE=0` turns it off) adds `POST /__qa/reset`
and lets login ask for a short token lifetime so session tests can check expiry.
Never run QA mode outside an isolated test environment.

## Answer key (planted bugs)

| # | Bug | v1 | v2 | Caught by |
|---|---|---|---|---|
| 1 | `approve` only checks that the caller is signed in: editors can approve, managers can approve their own report and reports from another organization | yes | fixed | role access, self-approval (from QA's answer to Q-01) and tenant cases |
| 2 | `GET /api/reports/{id}` has no organization check | yes | yes | tenant boundary cases |
| 3 | `POST /api/reports` copies unknown fields onto the record (mass assignment: `status`, `org_id`, `author`) | yes | yes | input case "tries to set protected fields" |

Expected results: v1 has 7 failing cases, v2 has 3 (4 fixed, 0 regressed).
