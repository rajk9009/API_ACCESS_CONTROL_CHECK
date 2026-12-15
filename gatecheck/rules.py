"""Detection rules. Each rule turns route facts into an explainable finding."""
from __future__ import annotations

import fnmatch
import re
from collections import defaultdict

from .models import Finding, Route

RULES: dict[str, dict[str, str]] = {
    "GC001": {
        "title": "Route has no authentication",
        "cwe": "CWE-306: Missing Authentication for Critical Function",
        "owasp": "API2:2023 Broken Authentication",
        "description": "Anyone on the network can call this endpoint without signing in.",
    },
    "GC002": {
        "title": "Privileged action without a role check",
        "cwe": "CWE-285: Improper Authorization",
        "owasp": "API5:2023 Broken Function Level Authorization",
        "description": "Any signed-in user can call an admin or destructive function.",
    },
    "GC003": {
        "title": "Object ID without an ownership check (BOLA/IDOR)",
        "cwe": "CWE-639: Authorization Bypass Through User-Controlled Key",
        "owasp": "API1:2023 Broken Object Level Authorization",
        "description": "A signed-in user can change the ID in the URL and reach someone else's record.",
    },
    "GC004": {
        "title": "Inconsistent protection across sibling routes",
        "cwe": "CWE-863: Incorrect Authorization",
        "owasp": "API1:2023 Broken Object Level Authorization",
        "description": "Another method on the same path enforces a check that this one skips.",
    },
    "GC005": {
        "title": "Debug or internal endpoint exposed",
        "cwe": "CWE-489: Active Debug Code",
        "owasp": "API8:2023 Security Misconfiguration",
        "description": "A debug/diagnostic endpoint is reachable without authentication.",
    },
    "GC006": {
        "title": "Relies only on the API gateway for authentication",
        "cwe": "CWE-1188: Insecure Default Initialization",
        "owasp": "API8:2023 Security Misconfiguration",
        "description": "The service trusts the gateway; a misrouted or internal call bypasses auth entirely.",
    },
}

MUTATING = {"POST", "PUT", "PATCH", "DELETE"}


def _matches(path: str, patterns: list[str]) -> bool:
    low = path.lower()
    return any(p.lower() in low for p in patterns)


def _segment_matches(path: str, patterns: list[str]) -> bool:
    segments = [s for s in re.split(r"[/{}_\-]", path.lower()) if s]
    return any(any(seg.startswith(p.lower()) for seg in segments) for p in patterns)


def is_public(route: Route, cfg: dict) -> bool:
    return any(fnmatch.fnmatch(route.key, pat) for pat in cfg.get("public_routes", []))


def _first(values: list[str], fallback: str) -> str:
    return values[0] if values else fallback


def recommendation(rule_id: str, route: Route, cfg: dict) -> str:
    auth_dep = _first(cfg["auth"]["python_dependencies"], "get_current_user")
    role_dep = _first(cfg["roles"]["python_dependencies"], "require_admin")
    auth_dec = _first(cfg["auth"]["python_decorators"], "login_required")
    role_dec = _first(cfg["roles"]["python_decorators"], "admin_required")
    auth_mw = _first(cfg["auth"]["express_middleware"], "authenticate")
    role_mw = _first(cfg["roles"]["express_middleware"], "requireRole")
    user_var = _first(route.user_vars, "user") if route.framework == "fastapi" else ("req.user" if route.framework == "express" else "current_user")
    resource = (route.id_params[0][:-3] if route.id_params and route.id_params[0].lower().endswith("_id") else "resource") or "resource"

    if rule_id in {"GC001", "GC005", "GC006"}:
        if rule_id == "GC005":
            return "Remove this endpoint from production builds, or protect it with an admin-only check and an IP allowlist."
        if route.framework == "fastapi":
            return f"Add the standard auth dependency: `{user_var}: User = Depends({auth_dep})`, or add the route to `public_routes` in .gatecheck.yml if it is intentionally public."
        if route.framework == "flask":
            return f"Decorate the view with `@{auth_dec}`, or list it under `public_routes` if it is intentionally public."
        return f"Add the `{auth_mw}` middleware: `router.{route.method.lower()}('{route.path}', {auth_mw}, handler)`."
    if rule_id == "GC002":
        if route.framework == "fastapi":
            return f"Require an admin role: add `dependencies=[Depends({role_dep})]` to the decorator (or use `{role_dep}` instead of `{auth_dep}`)."
        if route.framework == "flask":
            return f"Add `@{role_dec}` below the route decorator."
        return f"Add role middleware: `router.{route.method.lower()}('{route.path}', {auth_mw}, {role_mw}('admin'), handler)`."
    if rule_id in {"GC003", "GC004"}:
        if route.framework == "express":
            return f"Load the record, then reject it unless `{resource}.ownerId === req.user.id` (return 404 so IDs cannot be probed)."
        uv = f"{user_var}.id"
        return (f"After loading the {resource}, enforce ownership: `if {resource}.owner_id != {uv}: raise HTTPException(404)`; "
                f"or scope the query itself, e.g. `get_{resource}({route.id_params[0] if route.id_params else 'id'}, owner_id={uv})`.")
    return "Review the access control on this endpoint."


def _finding(rule_id: str, route: Route, severity: str, message: str, cfg: dict) -> Finding:
    meta = RULES[rule_id]
    f = Finding(
        rule_id=rule_id, title=meta["title"], severity=severity, message=message,
        recommendation=recommendation(rule_id, route, cfg), route=route,
        cwe=meta["cwe"], owasp=meta["owasp"],
    )
    reason = route.suppressions.get(rule_id) or route.suppressions.get("*")
    if reason:
        f.status = "suppressed"
        f.suppression_reason = reason
    return f


def evaluate(routes: list[Route], cfg: dict) -> list[Finding]:
    findings: list[Finding] = []
    by_path: dict[str, list[Route]] = defaultdict(list)
    for r in routes:
        by_path[r.path].append(r)

    for r in routes:
        if is_public(r, cfg):
            continue
        debug = _matches(r.path, cfg["debug_path_patterns"])
        privileged = _matches(r.path, cfg["privileged_path_patterns"])
        sensitive = _segment_matches(r.path, cfg["sensitive_path_patterns"])
        siblings = [s for s in by_path[r.path] if s is not r]

        if not r.authenticated:
            if debug:
                findings.append(_finding("GC005", r, "critical",
                    f"{r.key} looks like a debug/internal endpoint and has no authentication.", cfg))
            elif any(r.path.startswith(p) for p in cfg.get("gateway_protected_prefixes", [])):
                findings.append(_finding("GC006", r, "medium",
                    f"{r.key} has no in-service authentication and depends entirely on the API gateway.", cfg))
            else:
                sev = "critical" if privileged or (sensitive and r.method in MUTATING) else ("high" if sensitive or r.method in MUTATING else "medium")
                msg = f"{r.key} accepts requests without any sign-in check."
                protected = [s.key for s in siblings if s.authenticated]
                if protected:
                    msg += f" Sibling route(s) {', '.join(protected)} do require sign-in."
                findings.append(_finding("GC001", r, sev, msg, cfg))
            continue

        if not r.roles and (privileged or (r.method == "DELETE" and not r.ownership)):
            why = "an admin/internal path" if privileged else "a destructive DELETE"
            sev = "critical" if r.method in MUTATING or sensitive else "high"
            findings.append(_finding("GC002", r, sev,
                f"{r.key} is {why}, but only checks that the caller is signed in ({', '.join(r.auth)}); "
                "any user can call it.", cfg))
            continue

        if r.id_params and not r.ownership and not r.roles:
            stronger = [s for s in siblings if s.protection_level >= 2]
            if stronger:
                findings.append(_finding("GC004", r, "high",
                    f"{stronger[0].key} enforces ownership ({stronger[0].ownership_evidence or ', '.join(stronger[0].roles)}) "
                    f"but {r.key} does not; a user can act on another user's {r.id_params[0]}.", cfg))
            else:
                sev = "critical" if sensitive and r.method in MUTATING else ("high" if sensitive else "medium")
                findings.append(_finding("GC003", r, sev,
                    f"{r.key} takes `{r.id_params[0]}` from the URL but never checks that the record belongs to the caller.", cfg))
    return findings
