"""Stage 5: run approved test cases against one build and record pass / fail / inconclusive.

Safety rules (same as the GateCheck verifier):
* only hosts listed in qa.yml `allowed_hosts` are contacted, so production is never tested;
* test data is reset before every case through the QA build's reset endpoint;
* tokens and passwords never reach the evidence: headers are not stored, and bodies are masked.
"""
from __future__ import annotations

import json
import re
import time
from datetime import datetime, timezone
from typing import Any, Optional
from urllib.parse import urlparse

import httpx

from ..verifier import mask

EXPECTED = {
    "deny": {401, 403, 404},
    "deny_state": {400, 403, 404, 409, 422},
    "invalid": {400, 422},
    "session": {401, 403},
}
EXPECT_TEXT = {
    "allow": "success (2xx)",
    "deny": "refused (401, 403 or 404)",
    "deny_state": "rejected (400, 403, 404, 409 or 422)",
    "invalid": "rejected as invalid (400 or 422)",
    "session": "refused as not signed in (401 or 403)",
    "safe": "rejected, or saved without the protected values",
}


class RunError(Exception):
    pass


class StepFailed(Exception):
    """A setup or control step did not behave; the case cannot be judged."""


class Runner:
    def __init__(self, cfg: dict[str, Any], base_url: str, client: Optional[httpx.Client] = None):
        self.cfg = cfg
        self.base = base_url.rstrip("/")
        host = urlparse(self.base).hostname or ""
        if host not in (cfg.get("allowed_hosts") or []):
            raise RunError(f"Refusing to test {self.base}: host '{host}' is not in allowed_hosts in qa.yml. "
                           "Only isolated QA builds may be tested.")
        self.client = client or httpx.Client(base_url=self.base, timeout=cfg.get("timeout_s", 5))
        self.delay = (cfg.get("delay_ms", 0) or 0) / 1000
        self.login = cfg.get("login", {})
        self.ids = cfg.get("identities", {})

    # ------------------------------------------------------------------ HTTP helpers
    def _send(self, method: str, path: str, token: Optional[str] = None, body: Any = None) -> httpx.Response:
        if self.delay:
            time.sleep(self.delay)
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        return self.client.request(method, path, headers=headers, json=body if body is not None else None)

    def _login(self, name: str, ttl: Optional[int] = None) -> str:
        ident = self.ids.get(name)
        if not ident:
            raise StepFailed(f"Unknown test user '{name}' (add it under identities in qa.yml)")
        body = {"username": ident["username"], "password": ident["password"]}
        if ttl is not None:
            body[self.login.get("ttl_field", "ttl_seconds")] = ttl
        r = self._send("POST", self.login.get("path", "/api/auth/login"), body=body)
        if r.status_code != 200:
            raise StepFailed(f"Login as {name} failed with {r.status_code}")
        token = r.json().get(self.login.get("token_field", "access_token"))
        if not token:
            raise StepFailed(f"Login as {name} returned no token")
        return token

    def _token_for(self, who: str, cache: dict[str, str]) -> Optional[str]:
        if who == "anonymous":
            return None
        kind, _, name = who.partition(":") if ":" in who else ("", "", who)
        if kind == "":
            if name not in cache:
                cache[name] = self._login(name)
            return cache[name]
        if kind == "tampered":
            tok = self._token_for(name, cache)
            return tok[:-4] + ("AAAA" if not tok.endswith("AAAA") else "BBBB")
        if kind == "expired":
            tok = self._login(name, ttl=0)
            time.sleep(0.05)
            return tok
        if kind == "loggedout":
            tok = self._login(name)
            r = self._send("POST", self.login.get("logout_path", "/api/auth/logout"), token=tok)
            if r.status_code >= 300:
                raise StepFailed(f"Logout as {name} failed with {r.status_code}")
            return tok
        raise StepFailed(f"Unknown identity form '{who}'")

    def reset(self) -> None:
        path = self.cfg.get("reset_path")
        if not path:
            return
        r = self._send("POST", path)
        if r.status_code >= 300:
            raise StepFailed(f"Test data reset failed with {r.status_code}; is this a QA build?")

    # ------------------------------------------------------------------ one case
    def run_case(self, case: dict[str, Any]) -> dict[str, Any]:
        saved: dict[str, Any] = {}
        tokens: dict[str, str] = {}
        evidence: list[dict[str, Any]] = []
        try:
            self.reset()
            for step in case["steps"]:
                method, raw_path = step["call"].split(" ", 1)
                path = re.sub(r"\{(\w+)\}", lambda m: str(saved.get(m.group(1), m.group(0))), raw_path)
                if "{" in path:
                    raise StepFailed(f"No value for {path}; an earlier step did not save it")
                token = self._token_for(step["as"], tokens)
                body = step.get("body")
                r = self._send(method, path, token=token, body=body)
                data = _json(r)
                evidence.append(_evidence(step, method, path, body, r, data))
                for var, field in (step.get("save") or {}).items():
                    if isinstance(data, dict) and field in data:
                        saved[var] = data[field]
                if step.get("role") in ("setup", "control"):
                    if not 200 <= r.status_code < 300:
                        raise StepFailed(f"{step.get('role').title()} step '{step.get('note', step['call'])}' "
                                         f"returned {r.status_code}, so the test could not be set up")
                    continue
                status, reason = judge(step, r.status_code, data)
                return _result(case, status, reason, evidence, r.status_code)
            return _result(case, "inconclusive", "The case has no test step", evidence, None)
        except StepFailed as e:
            return _result(case, "inconclusive", str(e), evidence, None)
        except httpx.HTTPError as e:
            return _result(case, "inconclusive", f"Could not reach the build: {e.__class__.__name__}", evidence, None)

    # ------------------------------------------------------------------ all cases
    def run(self, cases: list[dict[str, Any]], label: str, build: str) -> dict[str, Any]:
        started = datetime.now(timezone.utc).isoformat(timespec="seconds")
        results = [self.run_case(c) for c in cases]
        totals = {k: sum(1 for r in results if r["status"] == k) for k in ("pass", "fail", "inconclusive")}
        return {"label": label, "build": build, "base_url": self.base, "started_at": started,
                "finished_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "totals": totals, "results": results}


# ---------------------------------------------------------------------- judging
def judge(step: dict[str, Any], code: int, data: Any) -> tuple[str, str]:
    expect = step["expect"]
    if code >= 500:
        return "inconclusive", f"The server failed with {code}; access could not be judged"
    if expect == "allow":
        if not 200 <= code < 300:
            return "fail", f"Expected {EXPECT_TEXT['allow']} for a permitted user, got {code}"
        bad = _check(step.get("check"), data)
        return ("fail", bad) if bad else ("pass", f"Got {code} as expected")
    if expect == "safe":
        if 400 <= code < 500:
            return "pass", f"Rejected with {code}"
        bad = _check(step.get("check"), data)
        return ("fail", bad) if bad else ("pass", f"Accepted with {code}, protected fields ignored")
    allowed = EXPECTED[expect]
    if code in allowed:
        return "pass", f"Got {code} as expected"
    if 200 <= code < 300:
        return "fail", f"Expected {EXPECT_TEXT[expect]}, but the request succeeded with {code}"
    return "inconclusive", f"Expected {EXPECT_TEXT[expect]}, got {code} (refused for a different reason)"


def _check(check: Optional[dict[str, Any]], data: Any) -> Optional[str]:
    if not check or not isinstance(data, dict):
        return None
    for k, v in (check.get("equals") or {}).items():
        if data.get(k) != v:
            return f"Response field `{k}` is {data.get(k)!r}, expected {v!r}"
    hits = [f"`{k}`={v!r}" for k, v in (check.get("forbid") or {}).items() if data.get(k) == v]
    if hits:
        return "The client was able to set protected fields: " + ", ".join(hits)
    return None


def _json(r: httpx.Response) -> Any:
    try:
        return r.json()
    except ValueError:
        return None


def _evidence(step, method, path, body, r, data) -> dict[str, Any]:
    text = json.dumps(data) if data is not None else r.text
    return {
        "as": step["as"], "role": step.get("role", "test"), "request": f"{method} {path}",
        "auth": "none" if step["as"] == "anonymous" else "Bearer token (not stored)",
        "body": mask(json.dumps(body))[:400] if body is not None else None,
        "status": r.status_code, "response": mask(text)[:400],
    }


def _result(case, status, reason, evidence, code) -> dict[str, Any]:
    return {"case_id": case["id"], "title": case["title"], "type": case["type"], "risk": case.get("risk", "medium"),
            "rules": case["rules"], "stories": case["stories"], "endpoint": case["endpoint"],
            "expected": EXPECT_TEXT.get(case["expect"], case["expect"]), "actual": code,
            "status": status, "reason": reason, "evidence": evidence}
