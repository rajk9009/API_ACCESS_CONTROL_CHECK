"""Dashboard API for the QA screens (served by `gatecheck serve`, under /api/qa)."""
from __future__ import annotations

import threading
from pathlib import Path
from typing import Any, Optional

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

from . import service
from .defects import build_defects, ci_summary
from .project import QAProject
from .runner import RunError

STATIC = Path(__file__).resolve().parent.parent / "dashboard"


class ReviewIn(BaseModel):
    ids: list[str]
    status: str
    note: str = ""


class AnswerIn(BaseModel):
    option: Optional[int] = None


class RunIn(BaseModel):
    build: str
    label: Optional[str] = None
    include_pending: bool = False


def add_qa_routes(app: FastAPI, folder: str, lock: threading.Lock) -> None:
    def project() -> QAProject:
        try:
            return QAProject(folder)
        except FileNotFoundError as e:
            raise HTTPException(404, str(e))

    def run_or_404(p: QAProject, label: str) -> dict[str, Any]:
        try:
            return p.load_run(label)
        except FileNotFoundError as e:
            raise HTTPException(404, str(e))

    @app.get("/qa")
    def qa_page() -> FileResponse:
        return FileResponse(STATIC / "qa.html")

    @app.get("/api/qa/overview")
    def overview() -> dict:
        with lock:
            p = project()
            plan = service.ensure_plan(p)
            runs = [p.load_run(n) for n in p.run_names()]
            return {
                "project": plan["project"], "reader": plan["reader"], "note": plan.get("note"),
                "generated_at": plan["generated_at"],
                "builds": p.cfg.get("builds", {}),
                "stories": plan["stories"], "rules": plan["rules"], "questions": plan["questions"],
                "unparsed": plan["unparsed"], "operations": plan["operations"],
                "runs": [{"label": r["label"], "build": r["build"], "started_at": r["started_at"], "totals": r["totals"]} for r in runs],
            }

    @app.get("/api/qa/cases")
    def cases() -> list:
        with lock:
            return service.ensure_plan(project())["cases"]

    @app.post("/api/qa/plan")
    def replan(mode: str = "auto") -> dict:
        with lock:
            plan = service.build_plan(project(), mode=mode)
            return {"rules": len(plan["rules"]), "questions": len(plan["questions"]), "cases": len(plan["cases"]), "reader": plan["reader"]}

    @app.post("/api/qa/review")
    def review(body: ReviewIn) -> dict:
        with lock:
            try:
                n = service.review_cases(project(), body.ids, body.status, by="dashboard", note=body.note)
            except ValueError as e:
                raise HTTPException(400, str(e))
            return {"updated": n}

    @app.post("/api/qa/questions/{qid}")
    def answer(qid: str, body: AnswerIn) -> dict:
        with lock:
            try:
                plan = service.answer_question(project(), qid, body.option)
            except ValueError as e:
                raise HTTPException(400, str(e))
            return {"rules": len(plan["rules"]), "cases": len(plan["cases"])}

    @app.post("/api/qa/runs")
    def start_run(body: RunIn) -> dict:
        with lock:
            try:
                run = service.run_build(project(), body.build, label=body.label, include_pending=body.include_pending)
            except (RunError, ValueError) as e:
                raise HTTPException(400, str(e))
            return {"label": run["label"], "totals": run["totals"]}

    @app.get("/api/qa/runs/{label}")
    def get_run(label: str) -> dict:
        with lock:
            return run_or_404(project(), label)

    @app.get("/api/qa/compare")
    def compare(before: str, after: str) -> dict:
        with lock:
            p = project()
            return service.compare_runs(run_or_404(p, before), run_or_404(p, after))

    @app.get("/api/qa/coverage")
    def get_coverage(run: Optional[str] = None) -> dict:
        with lock:
            p = project()
            return service.coverage(p, run_or_404(p, run) if run else None)

    @app.get("/api/qa/defects")
    def defects(run: str) -> list:
        with lock:
            p = project()
            return build_defects(run_or_404(p, run), p.plan(), p.cfg)

    @app.get("/api/qa/ci-summary")
    def summary(run: str, against: Optional[str] = None, fail_on: str = "any") -> dict:
        with lock:
            p = project()
            r = run_or_404(p, run)
            cmp = service.compare_runs(run_or_404(p, against), r) if against else None
            md, code = ci_summary(r, service.coverage(p, r), build_defects(r, p.plan(), p.cfg), cmp, fail_on)
            return {"markdown": md, "exit_code": code}
