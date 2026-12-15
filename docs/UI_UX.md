# UI / UX design

GateCheck has **three surfaces**, each designed for a different person at a different moment.

| Surface | Who | When | Goal |
|---|---|---|---|
| **PR comment** | Developer | While their pull request is open | "You added a risk; here is the one-line fix" without leaving GitHub |
| **Dashboard** | Security / tech lead | Weekly review, audits, demo day | "Where are we exposed, what is proven, what do we fix first?" |
| **Terminal (CLI)** | Developer, CI | Locally before pushing, or inside the pipeline | Fast, scriptable, exit code for the gate |

## Design principles
1. **Proof over noise.** A finding the verifier has confirmed is visually loudest (solid red). One it couldn't reproduce turns green. Teams fix what is proven first.
2. **Explain like a product manager, fix like an engineer.** Every finding has a plain-English "why it matters", a concrete abuse scenario, and copy-pasteable code in the project's own conventions.
3. **Only what's new, where the developer already is.** The PR comment lists new issues only; the baseline hides accepted debt.
4. **Safe by default, visible about it.** Settings shows exactly which host and methods the verifier may touch.
5. **Works offline and on a projector.** No external fonts or scripts; light and dark themes; high-contrast severity colours that are never the only signal (text labels on everything).

## Dashboard screens

### 1. Overview (the "first 10 seconds" screen)
* **Risk banner**: "8 access-control gaps found, 7 proven exploitable".
* **KPI tiles**: routes discovered, open findings (new / suppressed), proven exploitable (and not reproduced), % of routes requiring sign-in.
* **Top risks**: the five most urgent findings, proven ones first, each with its abuse scenario in one sentence.
* **Severity bar**, **protection coverage meters** (sign-in, ownership on routes with IDs, role checks) and the **OWASP API Top 10 mapping**.

### 2. Access matrix (the signature visual)
A table of every endpoint against three attacker types: **anonymous visitor**, **another customer's record**, **customer → admin action**.
Cells read *Blocked* (green), *Can access* (light red, static finding), **✓ Proven access** (solid red, verified with a live request), *Blocked in test* (green outline, a false positive filtered out), *Public by design* (blue) or *n/a*. A final column shows the detected protection (🔑 auth, 👑 role, 👤 owner check). Clicking any red cell opens the finding.

### 3. Findings list
Filter chips (severity; open / new / proven / not reproduced / suppressed) and search across endpoint, file and rule. Each row shows severity, issue, method + path, `file:line` and proof status.

### 4. Finding detail drawer
Slides in from the right, so the list keeps its context:
1. Header: severity, rule id, "New" badge, endpoint, file:line, handler.
2. **What's wrong**: the static finding.
3. **Why it matters**: data-sensitivity badge, verdict, confidence, source (Claude or built-in), explanation, abuse scenario.
4. **Proof**: *Verify exploit* button; evidence cards per identity (avatar, request, HTTP status, timing, masked response excerpt) and a verdict bar.
5. **Handler code** with line numbers, the route highlighted.
6. **Suggested fix** with *Copy*.
7. **False positive?** The exact suppression comment to paste.
8. **References**: OWASP and CWE.

### 5. Settings
Scan path, AI mode and model, public routes, verification target, allowed hosts and methods, test identities, and a CI snippet.

### Global chrome
Top bar with project name, scan metadata, **Rescan**, **Verify all**, **Export** (SARIF, JSON, copy PR comment) and the theme toggle. Toasts confirm every action; buttons show a spinner while working. Keyboard: Tab through rows, Enter opens a finding, Esc closes the drawer.

## Key user flows
* **Developer, PR flow:** push → CI comment "1 new critical issue: `GET /api/orders/{id}` has no ownership check" → open details → copy fix → push → check turns green.
* **Security lead, weekly review:** Overview → Verify all → Access matrix → filter "Proven" → assign fixes; review "Not reproduced" items and suppress them with a reason.
* **Demo flow:** see [DEMO_SCRIPT.md](DEMO_SCRIPT.md).

## Visual language
Severity: critical red, high orange, medium amber, low blue; method badges coloured by risk (DELETE red, PUT amber, GET green). Monospace for anything a developer might copy (paths, code, file:line). Cards with 12px radius and soft shadows, an 8px spacing grid, and a single accent blue for primary actions.
