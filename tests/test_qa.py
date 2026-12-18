"""Tests for GateCheck QA: requirement reading, case generation, runs against both ReportHub builds."""
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from gatecheck.qa import service
from gatecheck.qa.defects import build_defects, ci_summary
from gatecheck.qa.project import QAProject
from gatecheck.qa.requirements import operations, read_requirements
from gatecheck.qa.runner import RunError, Runner
from sample_app.reporthub.main import create_app

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "qa" / "reporthub"


@pytest.fixture()
def project(tmp_path):
    dst = tmp_path / "reporthub"
    shutil.copytree(SRC, dst, ignore=shutil.ignore_patterns("runs", "plan.json", "review.json", ".ai-cache.json"))
    p = QAProject(dst)
    p.cfg["delay_ms"] = 0
    return p


def run(project, build):
    with TestClient(create_app(build)) as client:
        return service.run_build(project, build, client=client, base_url="http://testserver")


def by_title(run_, text):
    return next(r for r in run_["results"] if text in r["title"])


def test_reader_extracts_rules_and_flags_unclear_criteria(project):
    read = read_requirements(project.requirements_text(), project.roles(), project.openapi(), mode="heuristic")
    rules = {(r["effect"], tuple(r["roles"]), r["action"], r["tenant"]) for r in read["rules"]}
    assert ("allow", ("manager",), "approve", "own") in rules
    assert ("deny", ("editor",), "approve", "any") in rules
    assert ("deny", ("*",), "get", "other") in rules
    kinds = sorted(q["kind"] for q in read["questions"])
    assert kinds == ["separation_of_duties", "vague", "vague"]
    assert all(r["endpoint"] for r in read["rules"]), "every rule maps to an API operation"


def test_answers_add_rules_and_case_ids_are_stable(project):
    first = service.build_plan(project, "heuristic")
    plan = service.answer_question(project, "Q-01", 0)
    assert len(plan["rules"]) == len(first["rules"]) + 1
    assert any(r["source"] == "answer:Q-01" and r["author"] == "self" for r in plan["rules"])
    assert {c["id"] for c in first["cases"]} <= {c["id"] for c in plan["cases"]}


def test_only_approved_cases_run(project):
    service.build_plan(project, "heuristic")
    with pytest.raises(ValueError):
        run(project, "v1")
    ids = [c["id"] for c in project.plan()["cases"]][:3]
    service.review_cases(project, ids, "approved")
    assert len(run(project, "v1")["results"]) == 3


def test_v1_bugs_found_and_v2_fix_detected(project):
    service.build_plan(project, "heuristic")
    service.answer_question(project, "Q-01", 0)
    service.review_cases(project, ["all"], "approved")
    v1, v2 = run(project, "v1"), run(project, "v2")
    assert by_title(v1, "editor_a approves manager_a's submitted")["status"] == "fail"
    assert by_title(v1, "manager_a approves own submitted")["status"] == "fail"
    assert by_title(v2, "editor_a approves manager_a's submitted")["status"] == "pass"
    assert by_title(v2, "manager_a approves own submitted")["status"] == "pass"
    for r in (v1, v2):   # cross-tenant read and mass assignment are in both builds
        assert by_title(r, "editor_b reads editor_a's draft report")["status"] == "fail"
        assert by_title(r, "tries to set protected fields")["status"] == "fail"
    for title in ("no token", "tampered token", "expired token", "after logout"):
        assert by_title(v2, title)["status"] == "pass"
    assert v2["totals"]["inconclusive"] == 0
    cmp = service.compare_runs(v1, v2)
    assert cmp["counts"]["fixed"] >= 3 and cmp["counts"]["regressed"] == 0


def test_evidence_masks_secrets_and_never_stores_tokens(project):
    service.build_plan(project, "heuristic")
    service.review_cases(project, ["all"], "approved")
    text = str(run(project, "v1"))
    assert "demo-pass" not in text
    assert "access_token" not in text


def test_defects_coverage_and_ci_gate(project):
    service.build_plan(project, "heuristic")
    service.review_cases(project, ["all"], "approved")
    v1, v2 = run(project, "v1"), run(project, "v2")
    defects = build_defects(v2, project.plan(), project.cfg)
    eps = {d["endpoint"] for d in defects}
    assert eps == {"GET /api/reports/{report_id}", "POST /api/reports"}
    d = defects[0]
    assert d["jira"]["fields"]["issuetype"]["name"] == "Bug" and d["jira"]["fields"]["project"]["key"] == "QA"
    assert "Steps to reproduce" in d["markdown"]
    cov = service.coverage(project, v2)
    assert cov["summary"]["open_questions"] == 3
    assert any(e["gaps"] for e in cov["endpoints"])
    _, any_code = ci_summary(v2, cov, defects, None, "any")
    _, new_code = ci_summary(v2, cov, defects, service.compare_runs(v1, v2), "new")
    assert any_code == 1 and new_code == 0


def test_runner_refuses_hosts_not_allowed(project):
    with pytest.raises(RunError):
        Runner(project.cfg, "https://reports.example.com")
