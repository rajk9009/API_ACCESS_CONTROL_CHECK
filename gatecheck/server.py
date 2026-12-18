"""Dashboard backend: serves the single-page UI and a small JSON API."""
from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from . import llm
from .ai_reviewer import Reviewer
from .config import load_config
from .reporters import to_markdown, to_sarif, write_json
from .scanner import recompute_stats, scan
from .verifier import VerificationError, Verifier

STATIC = Path(__file__).parent / "dashboard"


def create_app(report_path: str, config_path: str, scan_path: str = ".", ai_mode: str = "auto",
               qa_project: str | None = None) -> FastAPI:
    app = FastAPI(title="GateCheck dashboard", docs_url=None, redoc_url=None)
    lock = threading.Lock()
    state: dict[str, Any] = {"report": None}

    def cfg() -> dict:
        return load_config(config_path)

    def load() -> dict:
        if state["report"] is None:
            p = Path(report_path)
            if p.exists():
                state["report"] = json.loads(p.read_text())
            else:
                rescan()
        return state["report"]

    def save(report: dict) -> None:
        recompute_stats(report)
        write_json(report, report_path)
        state["report"] = report

    def rescan() -> dict:
        c = cfg()
        report, _ = scan(scan_path, c)
        Reviewer(c, mode=ai_mode).review_all(report)
        # keep earlier verification results for findings that still exist
        old = {f["id"]: f for f in (state["report"] or {}).get("findings", [])}
        for f in report["findings"]:
            if f["id"] in old and old[f["id"]].get("verification"):
                f["verification"] = old[f["id"]]["verification"]
        save(report)
        return report

    def find(report: dict, finding_id: str) -> dict:
        for f in report["findings"]:
            if f["id"] == finding_id:
                return f
        raise HTTPException(404, "Finding not found")

    @app.get("/")
    def index() -> FileResponse:
        return FileResponse(STATIC / "index.html")

    @app.get("/api/report")
    def get_report() -> dict:
        with lock:
            return load()

    @app.get("/api/settings")
    def get_settings() -> dict:
        c = cfg()
        v = c["verify"]
        reviewer = Reviewer(c, mode=ai_mode)
        return {
            "project": c.get("project"),
            "scan_path": str(Path(scan_path).resolve()),
            "ai_mode": reviewer.mode,
            "ai_provider": reviewer.provider,
            "ai_model": llm.provider_cfg(c.get("ai", {}), reviewer.provider)["model"] if reviewer.provider else None,
            "ai_status": llm.status(c.get("ai", {})),
            "verify": {"base_url": v["base_url"], "allowed_hosts": v["allowed_hosts"],
                       "allow_methods": v["allow_methods"], "identities": sorted(v["identities"].keys()),
                       "attacker": v.get("attacker"), "victim": v.get("victim")},
            "public_routes": c["public_routes"],
        }

    @app.post("/api/scan")
    def post_scan() -> dict:
        with lock:
            return rescan()

    @app.post("/api/findings/{finding_id}/verify")
    def verify_one(finding_id: str) -> dict:
        with lock:
            report = load()
            f = find(report, finding_id)
            try:
                f["verification"] = Verifier(cfg()).verify(f)
            except VerificationError as exc:
                raise HTTPException(400, str(exc))
            save(report)
            return f

    @app.post("/api/verify-all")
    def verify_all() -> dict:
        with lock:
            report = load()
            try:
                Verifier(cfg()).verify_all(report)
            except VerificationError as exc:
                raise HTTPException(400, str(exc))
            save(report)
            return report

    @app.get("/api/export/sarif")
    def export_sarif() -> dict:
        return to_sarif(load())

    @app.get("/api/export/markdown")
    def export_markdown() -> dict:
        return {"markdown": to_markdown(load())}

    if qa_project:
        from .qa.routes import add_qa_routes
        add_qa_routes(app, qa_project, lock)

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app
