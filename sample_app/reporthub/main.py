"""ReportHub: a small multi-tenant reporting API used as the QA demo target.

Two roles (editor, manager) in two organizations (Org A, Org B). Editors and
managers write reports and submit them; managers approve submitted reports.

Two builds run side by side so the QA platform can compare results:

    uvicorn sample_app.reporthub.main:app_v1 --port 8021   # build v1 (planted bugs)
    uvicorn sample_app.reporthub.main:app_v2 --port 8022   # build v2 (approval fixed)

Planted bugs (answer key in sample_app/reporthub/README.md):
  1. v1 only: approve checks only that the caller is signed in (self-approval,
     editors approving, cross-organization approval).
  2. v1 and v2: GET /api/reports/{report_id} has no organization check.
  3. v1 and v2: create copies unknown body fields onto the record (mass assignment).

All data is in memory and fictional. QA mode (on by default for this demo build)
adds POST /__qa/reset and lets login request a short token lifetime so session
tests can check expiry. Never enable QA mode outside an isolated test environment.
"""
from __future__ import annotations

import os
import secrets
import time
from typing import Optional

from fastapi import Depends, FastAPI, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field

USERS = {
    "editor_a": {"id": 1, "username": "editor_a", "role": "editor", "org": "org_a", "password": "editor_a-demo-pass"},
    "manager_a": {"id": 2, "username": "manager_a", "role": "manager", "org": "org_a", "password": "manager_a-demo-pass"},
    "editor_b": {"id": 3, "username": "editor_b", "role": "editor", "org": "org_b", "password": "editor_b-demo-pass"},
    "manager_b": {"id": 4, "username": "manager_b", "role": "manager", "org": "org_b", "password": "manager_b-demo-pass"},
}
DEFAULT_TTL = 3600


class Login(BaseModel):
    username: str
    password: str
    ttl_seconds: Optional[int] = Field(default=None, description="QA mode only: token lifetime for session tests")


class ReportIn(BaseModel):
    # BUG 3 (mass assignment): unknown fields are accepted and copied onto the record
    model_config = ConfigDict(extra="allow")
    title: str = Field(min_length=1, max_length=200)
    body: str = Field(default="", max_length=5000)


def create_app(build: str = "v1", qa_mode: Optional[bool] = None) -> FastAPI:
    if qa_mode is None:
        qa_mode = os.environ.get("REPORTHUB_QA_MODE", "1") == "1"
    app = FastAPI(title=f"ReportHub API (demo build {build})", version=build)
    bearer = HTTPBearer(auto_error=False)
    state: dict = {}

    def seed() -> None:
        state["tokens"] = {}          # token -> {user, exp}
        state["reports"] = {}
        state["next_id"] = 100
        for rid, author, org, st in [(10, "editor_a", "org_a", "approved"), (20, "editor_b", "org_b", "approved")]:
            state["reports"][rid] = {
                "id": rid, "title": f"Seed report {rid}", "body": "Fictional content.",
                "org_id": org, "author": author, "status": st, "approved_by": None,
            }

    seed()

    def get_current_user(creds: HTTPAuthorizationCredentials | None = Depends(bearer)) -> dict:
        tok = state["tokens"].get(creds.credentials) if creds else None
        if tok is None:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not signed in")
        if tok["exp"] <= time.time():
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Session expired")
        return USERS[tok["user"]]

    def load(report_id: int) -> dict:
        r = state["reports"].get(report_id)
        if r is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
        return r

    @app.get("/health")
    def health():
        return {"status": "ok", "build": build}

    @app.post("/api/auth/login")
    def login(body: Login):
        u = USERS.get(body.username)
        if not u or not secrets.compare_digest(u["password"], body.password):
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Bad credentials")
        ttl = DEFAULT_TTL
        if body.ttl_seconds is not None and qa_mode:
            ttl = max(0, min(body.ttl_seconds, DEFAULT_TTL))
        token = secrets.token_urlsafe(24)
        state["tokens"][token] = {"user": u["username"], "exp": time.time() + ttl}
        return {"access_token": token, "token_type": "bearer", "expires_in": ttl}

    @app.post("/api/auth/logout")
    def logout(creds: HTTPAuthorizationCredentials | None = Depends(bearer), user: dict = Depends(get_current_user)):
        state["tokens"].pop(creds.credentials, None)
        return {"status": "signed out"}

    @app.get("/api/reports")
    def list_reports(user: dict = Depends(get_current_user)):
        return [r for r in state["reports"].values() if r["org_id"] == user["org"]]

    @app.post("/api/reports", status_code=201)
    def create_report(payload: ReportIn, user: dict = Depends(get_current_user)):
        rid = state["next_id"]
        state["next_id"] += 1
        report = {"id": rid, "title": payload.title, "body": payload.body, "org_id": user["org"],
                  "author": user["username"], "status": "draft", "approved_by": None}
        report.update(payload.model_extra or {})   # BUG 3: client can set status, org_id, author...
        report["id"] = rid
        state["reports"][rid] = report
        return report

    @app.get("/api/reports/{report_id}")
    def get_report(report_id: int, user: dict = Depends(get_current_user)):
        # BUG 2: no organization check, so any signed-in user can read any report
        return load(report_id)

    @app.post("/api/reports/{report_id}/submit")
    def submit_report(report_id: int, user: dict = Depends(get_current_user)):
        r = load(report_id)
        if r["org_id"] != user["org"]:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
        if r["author"] != user["username"]:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the author can submit")
        if r["status"] != "draft":
            raise HTTPException(status.HTTP_409_CONFLICT, f"Cannot submit a {r['status']} report")
        r["status"] = "submitted"
        return r

    @app.post("/api/reports/{report_id}/approve")
    def approve_report(report_id: int, user: dict = Depends(get_current_user)):
        r = load(report_id)
        if build != "v1":
            if r["org_id"] != user["org"]:
                raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
            if user["role"] != "manager":
                raise HTTPException(status.HTTP_403_FORBIDDEN, "Managers only")
            if r["author"] == user["username"]:
                raise HTTPException(status.HTTP_403_FORBIDDEN, "You cannot approve your own report")
        # BUG 1 (v1): no role, organization or author check above
        if r["status"] != "submitted":
            raise HTTPException(status.HTTP_409_CONFLICT, f"Cannot approve a {r['status']} report")
        r["status"] = "approved"
        r["approved_by"] = user["username"]
        return r

    if qa_mode:
        @app.post("/__qa/reset", include_in_schema=False)
        def qa_reset():
            seed()
            return {"status": "reset"}

    return app


app_v1 = create_app("v1")
app_v2 = create_app("v2")
app = app_v1
