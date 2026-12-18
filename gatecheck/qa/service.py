"""Glue for the QA pipeline: plan, QA review, run, build-to-build comparison and coverage.

Used by both the CLI (`gatecheck qa ...`) and the dashboard API (`/api/qa/...`).
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

import httpx

from .generator import generate_cases
from .project import QAProject
from .requirements import apply_answers, operations, read_requirements
from .runner import Runner

SKIP_ACTIONS = {"health", "login", "logout"}


# ---------------------------------------------------------------------- plan
def build_plan(project: QAProject, mode: str = "auto") -> dict[str, Any]:
    openapi = project.openapi()
    ops = operations(openapi)
    cache = project.dir / project.cfg.get("ai", {}).get("cache_file", ".ai-cache.json")
    read = read_requirements(project.requirements_text(), project.roles(), openapi, mode=mode,
                             ai_cfg=project.cfg.get("ai", {}), cache_path=cache)
    review = project.review()
    answered = {q: i for q, i in review["answers"].items()}
    rules = read["rules"] + apply_answers(read, answered, ops)
    cases = generate_cases(project.cfg, ops, rules, openapi)
    for c in cases:
        c["review"] = review["cases"].get(c["id"], {}).get("status", "pending")
    for q in read["questions"]:
        q["answer"] = answered.get(q["id"])
    plan = {
        "project": project.cfg.get("project", project.dir.name),
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "reader": read["source"], "note": read.get("note"),
        "stories": _story_index(project.requirements_text()),
        "operations": [o for o in ops if o["action"] not in SKIP_ACTIONS],
        "rules": rules, "questions": read["questions"], "unparsed": read.get("unparsed", []),
        "cases": cases,
    }
    project.save_plan(plan)
    return plan


def _story_index(text: str) -> list[dict[str, str]]:
    from .requirements import parse_stories
    return [{"id": s["id"], "title": s["title"], "narrative": s["narrative"], "criteria": s["criteria"]}
            for s in parse_stories(text)]


def ensure_plan(project: QAProject) -> dict[str, Any]:
    return project.plan() or build_plan(project, mode="heuristic")


# ---------------------------------------------------------------------- QA review
def review_cases(project: QAProject, ids: list[str], status: str, by: str = "qa", note: str = "") -> int:
    if status not in ("approved", "rejected", "pending"):
        raise ValueError("status must be approved, rejected or pending")
    plan = ensure_plan(project)
    known = {c["id"] for c in plan["cases"]}
    if ids == ["all"]:
        ids = [c["id"] for c in plan["cases"]]
    review = project.review()
    n = 0
    for cid in ids:
        if cid not in known:
            continue
        review["cases"][cid] = {"status": status, "by": by, "note": note,
                                "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
        n += 1
    project.save_review(review)
    for c in plan["cases"]:
        c["review"] = review["cases"].get(c["id"], {}).get("status", "pending")
    project.save_plan(plan)
    return n


def answer_question(project: QAProject, qid: str, option: Optional[int]) -> dict[str, Any]:
    """Record QA's answer to an open question, then rebuild the plan so answer rules get test cases."""
    plan = ensure_plan(project)
    q = next((q for q in plan["questions"] if q["id"] == qid), None)
    if q is None:
        raise ValueError(f"No question {qid}")
    review = project.review()
    if option is None:
        review["answers"].pop(qid, None)
    else:
        if not 0 <= option < len(q.get("options", [])):
            raise ValueError(f"{qid} has options 0..{len(q.get('options', [])) - 1}")
        review["answers"][qid] = option
    project.save_review(review)
    reader = str(plan.get("reader", "")).split(":")[0]
    reader = reader if reader in ("claude", "openai") else "heuristic"
    return build_plan(project, mode=reader)


# ---------------------------------------------------------------------- run
def run_build(project: QAProject, build: str, label: Optional[str] = None, include_pending: bool = False,
              client: Optional[httpx.Client] = None, base_url: Optional[str] = None) -> dict[str, Any]:
    plan = ensure_plan(project)
    base = base_url or (project.cfg.get("builds") or {}).get(build)
    if not base:
        raise ValueError(f"No base URL for build '{build}' in qa.yml")
    wanted = {"approved", "pending"} if include_pending else {"approved"}
    cases = [c for c in plan["cases"] if c.get("review", "pending") in wanted]
    if not cases:
        raise ValueError("No approved test cases. Review them first: gatecheck qa approve --all (or in the dashboard).")
    runner = Runner(project.cfg, base, client=client)
    run = runner.run(cases, label or build, build)
    run["skipped_pending"] = sum(1 for c in plan["cases"] if c.get("review", "pending") == "pending" and not include_pending)
    run["skipped_rejected"] = sum(1 for c in plan["cases"] if c.get("review") == "rejected")
    project.save_run(run)
    return run


# ---------------------------------------------------------------------- compare builds
def compare_runs(a: dict[str, Any], b: dict[str, Any]) -> dict[str, Any]:
    ra = {r["case_id"]: r for r in a["results"]}
    rb = {r["case_id"]: r for r in b["results"]}
    buckets: dict[str, list[dict[str, Any]]] = {k: [] for k in
        ("fixed", "regressed", "still_failing", "still_passing", "changed_inconclusive", "new", "removed")}
    for cid, r in rb.items():
        before = ra.get(cid)
        row = {"case_id": cid, "title": r["title"], "endpoint": r["endpoint"], "risk": r["risk"],
               "before": before["status"] if before else None, "after": r["status"],
               "before_code": before["actual"] if before else None, "after_code": r["actual"]}
        if before is None:
            buckets["new"].append(row)
        elif before["status"] == "fail" and r["status"] == "pass":
            buckets["fixed"].append(row)
        elif before["status"] == "pass" and r["status"] == "fail":
            buckets["regressed"].append(row)
        elif before["status"] == "fail" and r["status"] == "fail":
            buckets["still_failing"].append(row)
        elif before["status"] == "pass" and r["status"] == "pass":
            buckets["still_passing"].append(row)
        else:
            buckets["changed_inconclusive"].append(row)
    for cid, r in ra.items():
        if cid not in rb:
            buckets["removed"].append({"case_id": cid, "title": r["title"], "endpoint": r["endpoint"],
                                       "risk": r["risk"], "before": r["status"], "after": None})
    return {"from": a["label"], "to": b["label"], "from_totals": a["totals"], "to_totals": b["totals"],
            "counts": {k: len(v) for k, v in buckets.items()}, **buckets}


# ---------------------------------------------------------------------- coverage
def coverage(project: QAProject, run: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    plan = ensure_plan(project)
    cases = plan["cases"]
    approved = [c for c in cases if c.get("review") == "approved"]
    results = {r["case_id"]: r["status"] for r in (run or {}).get("results", [])}

    rule_rows = []
    for rule in plan["rules"]:
        rc = [c for c in cases if rule["id"] in c["rules"]]
        ra = [c for c in rc if c.get("review") == "approved"]
        status = "covered" if ra else ("awaiting review" if rc else ("no endpoint" if not rule.get("endpoint") else "no cases"))
        rule_rows.append({"id": rule["id"], "story": rule["story"], "text": rule["text"], "endpoint": rule.get("endpoint"),
                          "cases": len(rc), "approved": len(ra), "status": status,
                          "results": _tally([results.get(c["id"]) for c in ra])})

    ep_rows = []
    for op in plan["operations"]:
        ep = f"{op['method']} {op['path']}"
        ec = [c for c in approved if c["endpoint"] == ep or any(s["call"].split(" ", 1)[0] == op["method"]
              and _same_path(s["call"].split(" ", 1)[1], op["path"]) and s.get("role") == "test" for s in c["steps"])]
        kinds = sorted({c["type"] for c in ec})
        ep_rows.append({"endpoint": ep, "action": op["action"], "approved_cases": len(ec), "types": kinds,
                        "gaps": [k for k in ("access", "tenant") if k not in kinds and op["has_id"]]
                        + ([] if ec else ["no tests"])})

    roles = list(dict.fromkeys(i["role"] for i in project.cfg.get("identities", {}).values()))
    role_of = {n: i["role"] for n, i in project.cfg.get("identities", {}).items()}
    actions = [o["action"] for o in plan["operations"]]
    matrix = []
    for role in roles:
        row = {"role": role, "cells": {}}
        for action in actions:
            cs = [c for c in approved if c["actor"] in role_of and role_of[c["actor"]] == role
                  and c["endpoint"].split(" ", 1)[1] == next(o["path"] for o in plan["operations"] if o["action"] == action)
                  and c["endpoint"].split(" ", 1)[0] == next(o["method"] for o in plan["operations"] if o["action"] == action)]
            row["cells"][action] = {"cases": len(cs), "results": _tally([results.get(c["id"]) for c in cs])}
        matrix.append(row)

    stories = []
    for s in plan["stories"]:
        rs = [r for r in plan["rules"] if r["story"] == s["id"]]
        qs = [q for q in plan["questions"] if q["story"] == s["id"]]
        stories.append({"id": s["id"], "title": s["title"], "criteria": len(s["criteria"]), "rules": len(rs),
                        "open_questions": sum(1 for q in qs if q.get("answer") is None)})

    open_q = [q for q in plan["questions"] if q.get("answer") is None]
    covered = sum(1 for r in rule_rows if r["status"] == "covered")
    return {
        "summary": {"rules": len(rule_rows), "rules_covered": covered,
                    "rule_coverage_pct": round(100 * covered / len(rule_rows)) if rule_rows else 0,
                    "endpoints": len(ep_rows), "endpoints_tested": sum(1 for e in ep_rows if e["approved_cases"]),
                    "cases": len(cases), "approved": len(approved),
                    "pending": sum(1 for c in cases if c.get("review", "pending") == "pending"),
                    "rejected": sum(1 for c in cases if c.get("review") == "rejected"),
                    "open_questions": len(open_q)},
        "rules": rule_rows, "endpoints": ep_rows, "roles": roles, "actions": actions, "matrix": matrix,
        "stories": stories, "open_questions": open_q, "run": (run or {}).get("label"),
    }


def _same_path(call_path: str, op_path: str) -> bool:
    import re
    return re.sub(r"\{[^}]+\}", "{}", call_path) == re.sub(r"\{[^}]+\}", "{}", op_path)


def _tally(statuses: list[Optional[str]]) -> dict[str, int]:
    out = {"pass": 0, "fail": 0, "inconclusive": 0, "not_run": 0}
    for s in statuses:
        out[s if s in out else "not_run"] += 1
    return out
