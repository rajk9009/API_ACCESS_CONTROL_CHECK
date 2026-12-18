"""`gatecheck qa ...` commands.

    gatecheck qa plan       --project qa/reporthub [--ai auto|claude|off]
    gatecheck qa questions  --project qa/reporthub
    gatecheck qa answer     --project qa/reporthub Q-01 0
    gatecheck qa cases      --project qa/reporthub
    gatecheck qa approve    --project qa/reporthub (--all | TC-xxxx ...) [--reject]
    gatecheck qa run        --project qa/reporthub --build v1
    gatecheck qa compare    --project qa/reporthub v1 v2
    gatecheck qa coverage   --project qa/reporthub [--run v2]
    gatecheck qa defects    --project qa/reporthub --run v2 [--out defects/]
    gatecheck qa ci-summary --project qa/reporthub --run v2 [--against v1] [--fail-on any|new]
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from . import service
from .defects import build_defects, ci_summary
from .project import QAProject
from .runner import RunError

ICON = {"pass": "PASS", "fail": "FAIL", "inconclusive": "????"}


def _p(a) -> QAProject:
    return QAProject(a.project)


def cmd_plan(a) -> int:
    mode = {"off": "heuristic"}.get(a.ai, a.ai)
    plan = service.build_plan(_p(a), mode=mode)
    print(f"Read requirements with: {plan['reader']}" + (f"  ({plan['note']})" if plan.get("note") else ""))
    print(f"{len(plan['rules'])} access rules, {len(plan['questions'])} questions for QA, {len(plan['cases'])} test cases")
    for r in plan["rules"]:
        roles = ",".join(r["roles"])
        print(f"  {r['id']} {r['story']} {r['effect']:5} {roles:15} {r['action']:8} tenant={r['tenant']:5} author={r['author']:5} state={r['state']}")
    open_q = [q for q in plan["questions"] if q.get("answer") is None]
    if open_q:
        print(f"\n{len(open_q)} unclear criteria need a QA answer before they are automated:")
        for q in open_q:
            print(f"  {q['id']} ({q['story']}): {q['question']}")
        print("Answer with: gatecheck qa answer --project", a.project, "Q-01 0")
    return 0


def cmd_questions(a) -> int:
    plan = service.ensure_plan(_p(a))
    for q in plan["questions"]:
        state = "open" if q.get("answer") is None else f"answered: {q['options'][q['answer']]['label']}"
        print(f"{q['id']} ({q['story']}, {q['kind']}) [{state}]\n  Criterion: {q['criterion']}\n  {q['question']}")
        for i, o in enumerate(q.get("options", [])):
            print(f"    {i}. {o['label']}" + ("  -> adds a rule" if o.get("adds_rule") else ""))
    return 0


def cmd_answer(a) -> int:
    plan = service.answer_question(_p(a), a.question, None if a.option == "clear" else int(a.option))
    print(f"Recorded. The plan now has {len(plan['rules'])} rules and {len(plan['cases'])} test cases.")
    return 0


def cmd_cases(a) -> int:
    plan = service.ensure_plan(_p(a))
    for c in plan["cases"]:
        print(f"{c['id']} [{c.get('review', 'pending'):8}] {c['type']:8} expect={c['expect']:10} {c['title']}")
    return 0


def cmd_approve(a) -> int:
    ids = ["all"] if a.all else a.ids
    if not ids:
        print("Give case IDs or --all")
        return 2
    n = service.review_cases(_p(a), ids, "rejected" if a.reject else "approved", by=a.by, note=a.note or "")
    print(f"{'Rejected' if a.reject else 'Approved'} {n} test case(s).")
    return 0


def cmd_run(a) -> int:
    try:
        run = service.run_build(_p(a), a.build, label=a.label, include_pending=a.include_pending)
    except (RunError, ValueError) as e:
        print(f"error: {e}")
        return 2
    for r in run["results"]:
        print(f"  {ICON[r['status']]} {r['case_id']} {r['title']}  ({r['reason']})")
    t = run["totals"]
    print(f"\nBuild {run['build']}: {t['pass']} passed, {t['fail']} failed, {t['inconclusive']} inconclusive."
          + (f" {run['skipped_pending']} cases awaiting review were skipped." if run.get("skipped_pending") else ""))
    return 0


def cmd_compare(a) -> int:
    p = _p(a)
    cmp = service.compare_runs(p.load_run(a.before), p.load_run(a.after))
    c = cmp["counts"]
    print(f"{cmp['from']} -> {cmp['to']}: {c['fixed']} fixed, {c['regressed']} regressed, {c['still_failing']} still failing, "
          f"{c['still_passing']} still passing, {c['new']} new, {c['removed']} removed")
    for key in ("fixed", "regressed", "still_failing", "changed_inconclusive", "new"):
        for x in cmp[key]:
            print(f"  {key:20} {x['case_id']} {x['title']}  ({x['before']} -> {x['after']})")
    return 0


def cmd_coverage(a) -> int:
    p = _p(a)
    run = p.load_run(a.run) if a.run else None
    cov = service.coverage(p, run)
    s = cov["summary"]
    print(f"Rules with approved tests: {s['rules_covered']}/{s['rules']} ({s['rule_coverage_pct']}%)")
    print(f"Endpoints tested: {s['endpoints_tested']}/{s['endpoints']}   Open questions: {s['open_questions']}")
    print(f"Cases: {s['approved']} approved, {s['pending']} awaiting review, {s['rejected']} rejected")
    for r in cov["rules"]:
        if r["status"] != "covered":
            print(f"  gap: {r['id']} {r['status']}: {r['text']}")
    for e in cov["endpoints"]:
        if e["gaps"]:
            print(f"  gap: {e['endpoint']} missing {', '.join(e['gaps'])} tests")
    print("\nRole x action (approved cases):")
    print("  " + "role".ljust(10) + "".join(x.ljust(10) for x in cov["actions"]))
    for row in cov["matrix"]:
        print("  " + row["role"].ljust(10) + "".join(str(row["cells"][x]["cases"]).ljust(10) for x in cov["actions"]))
    return 0


def cmd_defects(a) -> int:
    p = _p(a)
    run = p.load_run(a.run)
    defects = build_defects(run, p.plan(), p.cfg)
    if not defects:
        print("No failures, so no defects.")
        return 0
    out = Path(a.out) if a.out else p.runs_dir / f"{run['label']}-defects"
    out.mkdir(parents=True, exist_ok=True)
    for d in defects:
        (out / f"{d['id']}.md").write_text(d["markdown"] + "\n")
        (out / f"{d['id']}.jira.json").write_text(json.dumps(d["jira"], indent=2) + "\n")
        print(f"  {d['priority']:7} {d['id']} {d['title']}  ({len(d['cases'])} case{'s' if len(d['cases']) != 1 else ''})")
    print(f"\nWrote {len(defects)} defect(s) to {out} (Markdown + Jira create-issue JSON). Review before filing.")
    return 0


def cmd_ci_summary(a) -> int:
    p = _p(a)
    run = p.load_run(a.run)
    cmp = service.compare_runs(p.load_run(a.against), run) if a.against else None
    md, code = ci_summary(run, service.coverage(p, run), build_defects(run, p.plan(), p.cfg), cmp, a.fail_on)
    if a.out:
        Path(a.out).write_text(md + "\n")
    print(md)
    return code


def add_parser(sub) -> None:
    q = sub.add_parser("qa", help="Security QA: requirements -> reviewed test cases -> runs, coverage and defects")
    qs = q.add_subparsers(dest="qa_command", required=True)

    def cmd(name, fn, help_):
        x = qs.add_parser(name, help=help_)
        x.add_argument("--project", default="qa/reporthub", help="QA project folder containing qa.yml")
        x.set_defaults(func=fn)
        return x

    x = cmd("plan", cmd_plan, "Read stories into rules and questions, then generate test cases")
    x.add_argument("--ai", choices=["auto", "claude", "openai", "heuristic", "off"], default="auto",
                   help="auto: ai.provider from qa.yml if its key is set, else the other provider, else the built-in reader")
    cmd("questions", cmd_questions, "List unclear acceptance criteria and their answer options")
    x = cmd("answer", cmd_answer, "Answer a question (option number, or 'clear')")
    x.add_argument("question")
    x.add_argument("option")
    cmd("cases", cmd_cases, "List generated test cases and their review status")
    x = cmd("approve", cmd_approve, "Approve (or --reject) test cases for automation")
    x.add_argument("ids", nargs="*")
    x.add_argument("--all", action="store_true")
    x.add_argument("--reject", action="store_true")
    x.add_argument("--by", default="qa")
    x.add_argument("--note")
    x = cmd("run", cmd_run, "Run approved cases against a build listed in qa.yml")
    x.add_argument("--build", required=True)
    x.add_argument("--label")
    x.add_argument("--include-pending", action="store_true", help="Also run cases not yet reviewed")
    x = cmd("compare", cmd_compare, "Compare two runs (fixed / regressed / still failing)")
    x.add_argument("before")
    x.add_argument("after")
    x = cmd("coverage", cmd_coverage, "Show coverage gaps")
    x.add_argument("--run")
    x = cmd("defects", cmd_defects, "Write Jira-ready defects for a run's failures")
    x.add_argument("--run", required=True)
    x.add_argument("--out")
    x = cmd("ci-summary", cmd_ci_summary, "Print a CI/CD summary and exit 1 when the gate fails")
    x.add_argument("--run", required=True)
    x.add_argument("--against", help="Earlier run to compare with")
    x.add_argument("--fail-on", choices=["any", "new"], default="any")
    x.add_argument("--out")
