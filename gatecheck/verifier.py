"""Dynamic verifier: replays requests as different identities to prove a finding.

Safety rails (non-negotiable for real organisations):
* only hosts listed in verify.allowed_hosts are contacted (never production);
* only methods in verify.allow_methods are sent (GET-only by default);
* mutating requests use `write_fixtures` (sacrificial records) when provided;
* a small delay between requests; response bodies are truncated and secrets masked.
"""
from __future__ import annotations

import re
import time
from typing import Any, Optional
from urllib.parse import urlparse

import httpx

SECRET_RE = re.compile(r'("?[\w-]*(?:secret|password|passwd|token|api[_-]?key|private)[\w-]*"?\s*[:=]\s*"?)([^",\s}]{2})([^",\s}]*)', re.I)


class VerificationError(Exception):
    pass


def mask(text: str) -> str:
    return SECRET_RE.sub(lambda m: f"{m.group(1)}{m.group(2)}{'*' * min(len(m.group(3)), 8)}", text)


class Verifier:
    def __init__(self, cfg: dict, client: Optional[httpx.Client] = None):
        self.cfg = cfg["verify"]
        base = self.cfg["base_url"].rstrip("/")
        host = urlparse(base).hostname or ""
        if host not in self.cfg.get("allowed_hosts", []):
            raise VerificationError(
                f"Refusing to test {base}: host '{host}' is not in verify.allowed_hosts. "
                "Only point GateCheck at local or staging environments.")
        self.base = base
        self.client = client or httpx.Client(base_url=base, timeout=self.cfg.get("timeout_s", 5))
        self._tokens: dict[str, Optional[str]] = {}

    # ------------------------------------------------------------------ identities
    def headers_for(self, identity: str) -> dict[str, str]:
        if identity == "anonymous":
            return {}
        ident = self.cfg["identities"].get(identity)
        if not ident:
            raise VerificationError(f"Identity '{identity}' is not configured under verify.identities")
        login = self.cfg["login"]
        header, scheme = login.get("header", "Authorization"), login.get("scheme", "Bearer")
        if "token" in ident:
            return {header: f"{scheme} {ident['token']}".strip()}
        if identity not in self._tokens:
            body = {k: v for k, v in ident.items() if k in ("username", "password", "email")}
            resp = self.client.post(login["path"], json=body)
            if resp.status_code >= 400:
                raise VerificationError(f"Login failed for {identity}: HTTP {resp.status_code}")
            self._tokens[identity] = resp.json().get(login.get("token_field", "access_token"))
        return {header: f"{scheme} {self._tokens[identity]}".strip()}

    # ------------------------------------------------------------------ requests
    def _url(self, route: dict[str, Any]) -> tuple[Optional[str], Optional[str]]:
        mutating = route["method"] in {"POST", "PUT", "PATCH", "DELETE"}
        fixtures = dict(self.cfg.get("fixtures", {}))
        if mutating:
            fixtures.update(self.cfg.get("write_fixtures", {}))
        path = route["path"]
        for p in route.get("path_params", []):
            if p not in fixtures:
                return None, f"No fixture value for path parameter '{p}' (add it under verify.fixtures)"
            path = path.replace("{" + p + "}", str(fixtures[p]))
        return path, None

    def _send(self, identity: str, route: dict[str, Any], path: str) -> dict[str, Any]:
        body = self.cfg.get("bodies", {}).get(route["key"])
        if body is None and route["method"] in {"POST", "PUT", "PATCH"}:
            body = {}
        started = time.perf_counter()
        resp = self.client.request(route["method"], path, headers=self.headers_for(identity), json=body)
        elapsed = round((time.perf_counter() - started) * 1000, 1)
        time.sleep(self.cfg.get("delay_ms", 50) / 1000)
        return {
            "identity": identity,
            "method": route["method"],
            "url": path,
            "status": resp.status_code,
            "elapsed_ms": elapsed,
            "response_excerpt": mask(resp.text[:400]),
        }

    # ------------------------------------------------------------------ verdicts
    def verify(self, finding: dict[str, Any]) -> dict[str, Any]:
        route = finding["route"]
        result: dict[str, Any] = {"status": "skipped", "summary": "", "evidence": [], "tested_at": time.strftime("%Y-%m-%dT%H:%M:%S")}
        if route["method"] not in self.cfg.get("allow_methods", ["GET"]):
            result["summary"] = f"{route['method']} is not in verify.allow_methods (GET-only by default for safety)."
            return result
        path, problem = self._url(route)
        if problem:
            result["summary"] = problem
            return result

        rule = finding["rule_id"]
        attacker, victim = self.cfg.get("attacker", "user_a"), self.cfg.get("victim", "user_b")
        try:
            if rule in {"GC001", "GC005", "GC006"}:
                ev = self._send("anonymous", route, path)
                result["evidence"].append(ev)
                ok = 200 <= ev["status"] < 300
                result["status"] = "confirmed" if ok else ("not_reproduced" if ev["status"] in (401, 403, 404) else "inconclusive")
                result["summary"] = (f"Anonymous request returned HTTP {ev['status']}: no sign-in was required."
                                     if ok else f"Anonymous request was rejected (HTTP {ev['status']}).")
            elif rule == "GC002":
                ev = self._send(attacker, route, path)
                result["evidence"].append(ev)
                ok = 200 <= ev["status"] < 300
                result["status"] = "confirmed" if ok else ("not_reproduced" if ev["status"] in (401, 403, 404) else "inconclusive")
                result["summary"] = (f"Non-admin user '{attacker}' performed this privileged action (HTTP {ev['status']})."
                                     if ok else f"Non-admin user '{attacker}' was blocked (HTTP {ev['status']}).")
            else:  # GC003 / GC004 - object level
                if route["method"] == "GET":
                    owner_ev = self._send(victim, route, path)
                    owner_ev["role"] = "owner (control)"
                    result["evidence"].append(owner_ev)
                ev = self._send(attacker, route, path)
                ev["role"] = "attacker"
                result["evidence"].append(ev)
                ok = 200 <= ev["status"] < 300
                result["status"] = "confirmed" if ok else ("not_reproduced" if ev["status"] in (401, 403, 404) else "inconclusive")
                result["summary"] = (f"User '{attacker}' accessed a record owned by '{victim}' (HTTP {ev['status']})."
                                     if ok else f"User '{attacker}' was blocked from '{victim}''s record (HTTP {ev['status']}): "
                                     "ownership is likely enforced somewhere the scanner cannot see. Consider a suppression or "
                                     "adding the helper to ownership.functions.")
        except (httpx.HTTPError, VerificationError) as exc:
            result["status"] = "error"
            result["summary"] = str(exc)
        return result

    def verify_all(self, report: dict[str, Any], only: Optional[str] = None) -> None:
        # GETs first, destructive methods last
        order = {"GET": 0, "PUT": 1, "PATCH": 1, "POST": 2, "DELETE": 3}
        targets = [f for f in report["findings"] if f["status"] == "open" and (only is None or f["id"] == only)]
        for f in sorted(targets, key=lambda f: order.get(f["route"]["method"], 2)):
            f["verification"] = self.verify(f)
