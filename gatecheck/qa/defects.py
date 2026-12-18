"""Stage 6: Jira-ready defects and a CI/CD summary.

One defect per failing endpoint, listing every failing case on it. Evidence is already masked by the
runner (no tokens, no passwords). The Jira payload matches the Jira Cloud REST v2 "create issue" body;
GateCheck never sends it: QA reviews it and files it with their own Jira access.
"""
from __future__ import annotations

import hashlib
from typing import Any, Optional

PRIORITY = {"critical": "Highest", "high": "High", "medium": "Medium", "low": "Low"}
RANK = {"critical": 3, "high": 2, "medium": 1, "low": 0}
TYPE_LABEL = {"access": "Broken access control (wrong role)", "tenant": "Cross-tenant access",
              "workflow": "Business rule bypass", "session": "Session handling", "input": "Input validation"}


def build_defects(run: dict[str, Any], plan: dict[str, Any], cfg: dict[str, Any]) -> list[dict[str, Any]]:
    fails = [r for r in run["results"] if r["status"] == "fail"]
    by_ep: dict[str, list[dict[str, Any]]] = {}
    for r in fails:
        by_ep.setdefault(r["endpoint"], []).append(r)
    rules = {r["id"]: r for r in plan.get("rules", [])}
    stories = {s["id"]: s for s in plan.get("stories", [])}
    dcfg = cfg.get("defects", {})
    out = []
    for ep, rs in by_ep.items():
        rs.sort(key=lambda r: -RANK.get(r["risk"], 1))
        risk = rs[0]["risk"]
        kinds = sorted({r["type"] for r in rs}, key=lambda k: list(TYPE_LABEL).index(k) if k in TYPE_LABEL else 9)
        title = f"[Security] {ep}: {TYPE_LABEL.get(kinds[0], kinds[0]).lower()}" + (f" (+{len(kinds) - 1} more)" if len(kinds) > 1 else "")
        story_ids = sorted({s for r in rs for s in r["stories"] if s in stories})
        rule_ids = sorted({x for r in rs for x in r["rules"]})
        md = _markdown(title, ep, rs, risk, run, [rules[x] for x in rule_ids if x in rules], [stories[s] for s in story_ids])
        key = hashlib.sha1(f"{ep}|{','.join(sorted(r['case_id'] for r in rs))}".encode()).hexdigest()[:8]
        labels = ["gatecheck-qa", "security"] + [f"case-{r['case_id']}" for r in rs] + [k for k in kinds]
        out.append({
            "id": f"DEF-{key.upper()}", "title": title, "endpoint": ep, "risk": risk, "priority": PRIORITY.get(risk, "Medium"),
            "types": kinds, "cases": [r["case_id"] for r in rs], "stories": story_ids, "rules": rule_ids,
            "build": run["build"], "markdown": md,
            "jira": {"fields": {
                "project": {"key": dcfg.get("project_key", "QA")},
                "issuetype": {"name": "Bug"},
                "summary": title[:250],
                "priority": {"name": PRIORITY.get(risk, "Medium")},
                "labels": labels,
                "components": [{"name": dcfg["component"]}] if dcfg.get("component") else [],
                "description": md,
            }},
        })
    out.sort(key=lambda d: -RANK.get(d["risk"], 1))
    return out


def _markdown(title, ep, rs, risk, run, rules, stories) -> str:
    L = [f"h2. {title}", "",
         f"*Build:* {run['build']} ({run['base_url']})  *Run:* {run['label']} at {run['started_at']}",
         f"*Severity:* {risk}  *Failing cases:* {len(rs)}", ""]
    if stories:
        L.append("*Requirements affected:*")
        L += [f"* {s['id']} {s['title']}" for s in stories]
        L.append("")
    if rules:
        L.append("*Rules broken:*")
        L += [f"* {r['id']}: {r['text']}" for r in rules]
        L.append("")
    for r in rs:
        L += [f"h3. {r['case_id']}: {r['title']}",
              f"*Expected:* {r['expected']}", f"*Actual:* {r['actual']}. {r['reason']}", "",
              "*Steps to reproduce* (test users from the QA environment; tokens not shown):"]
        for i, e in enumerate(r["evidence"], 1):
            body = f" with body {{noformat}}{e['body']}{{noformat}}" if e.get("body") else ""
            L.append(f"# As *{e['as']}*: {e['request']}{body} -> {e['status']}")
        last = r["evidence"][-1] if r["evidence"] else None
        if last:
            L += ["", "*Response (masked):*", "{noformat}", last["response"], "{noformat}", ""]
    L += ["h3. Suggested fix",
          _fix_hint(rs), "",
          "_Filed from GateCheck QA. Evidence is masked; re-run the listed cases after the fix to confirm._"]
    return "\n".join(L)


def _fix_hint(rs) -> str:
    kinds = {r["type"] for r in rs}
    hints = []
    if "access" in kinds or "workflow" in kinds:
        hints.append("Check the caller's role and, for approvals, that the caller is not the author, before changing state.")
    if "tenant" in kinds:
        hints.append("Load the record scoped to the caller's organization and return 404 when it belongs to another one.")
    if "input" in kinds:
        hints.append("Accept only the documented fields (reject unknown fields, or copy allowed fields explicitly).")
    if "session" in kinds:
        hints.append("Reject expired, altered and logged-out tokens on every request.")
    return " ".join(hints)


# ---------------------------------------------------------------------- CI summary
def ci_summary(run: dict[str, Any], cov: dict[str, Any], defects: list[dict[str, Any]],
               cmp: Optional[dict[str, Any]] = None, fail_on: str = "any") -> tuple[str, int]:
    t = run["totals"]
    s = cov["summary"]
    new_fail = (cmp["counts"]["regressed"] + sum(1 for x in cmp["new"] if x["after"] == "fail")) if cmp else t["fail"]
    blocking = t["fail"] if fail_on == "any" else new_fail
    verdict = "FAILED" if blocking else "PASSED"
    L = [f"## GateCheck QA: {verdict}", "",
         f"Build **{run['build']}** ({run['label']}): {t['pass']} passed, {t['fail']} failed, {t['inconclusive']} inconclusive.", ""]
    if cmp:
        c = cmp["counts"]
        L += [f"Compared with **{cmp['from']}**: {c['fixed']} fixed, {c['regressed']} regressed, "
              f"{c['still_failing']} still failing, {c['new']} new cases.", ""]
    L += ["| Coverage | |", "|---|---|",
          f"| Rules with approved tests | {s['rules_covered']}/{s['rules']} ({s['rule_coverage_pct']}%) |",
          f"| Endpoints tested | {s['endpoints_tested']}/{s['endpoints']} |",
          f"| Cases approved / awaiting review / rejected | {s['approved']} / {s['pending']} / {s['rejected']} |",
          f"| Open questions for QA | {s['open_questions']} |", ""]
    if defects:
        L += ["**Defects ready for Jira:**", ""]
        L += [f"- `{d['priority']}` {d['title']} ({len(d['cases'])} case{'s' if len(d['cases']) != 1 else ''})" for d in defects]
        L.append("")
    if cmp and cmp["fixed"]:
        L += ["**Fixed in this build:**", ""] + [f"- {x['case_id']} {x['title']}" for x in cmp["fixed"]] + [""]
    gate = f"Gate: fail on {'any failure' if fail_on == 'any' else 'new failures only'}; {blocking} blocking."
    L.append(gate)
    return "\n".join(L), (1 if blocking else 0)
