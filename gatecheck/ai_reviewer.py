"""AI review of findings.

* mode "claude": ask Claude to read the handler, judge the finding, rate data
  sensitivity and draft a minimal fix in the project's own conventions.
* mode "template": deterministic explanation + fix (no network, no data leaves
  the machine). Used when AI is off, unavailable, or a call fails.

Results are cached on disk so demos and CI re-runs are fast and repeatable.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any, Literal, Optional

SYSTEM_PROMPT = """You are a senior application-security engineer reviewing an API endpoint for
broken access control on behalf of the team that owns the code (defensive review).
You receive one static-analysis finding, the route facts the scanner extracted, the
handler source, and the organisation's auth conventions.

Decide whether the finding is real by reading the handler carefully. Ownership may be
enforced indirectly (a scoped repository, a helper, a query filter); if so, say the
finding is likely a false positive. Rate the sensitivity of the data or action exposed.
Explain the risk in two or three plain sentences a product manager can follow. Describe
the abuse scenario concretely but without exploit code. Propose the smallest code change
that fixes it, using the project's existing helpers named in the conventions; return only
the changed handler code in suggested_fix."""

Verdict = Literal["likely_vulnerable", "likely_false_positive", "uncertain"]
Sensitivity = Literal["pii", "financial", "admin_action", "secrets", "internal", "low"]


def _model_classes():
    from pydantic import BaseModel, Field

    class AIReview(BaseModel):
        verdict: Verdict
        data_sensitivity: Sensitivity
        confidence: int = Field(description="0-100")
        explanation: str
        abuse_scenario: str
        suggested_fix: str

    return AIReview


# ----------------------------------------------------------------------------- templates
_SENSITIVITY_HINTS = [
    ("secret", "secrets"), ("config", "secrets"), ("env", "secrets"), ("payment", "financial"),
    ("invoice", "financial"), ("refund", "financial"), ("revenue", "financial"), ("order", "financial"),
    ("admin", "admin_action"), ("user", "pii"), ("profile", "pii"), ("account", "pii"), ("patient", "pii"),
]


def _sensitivity(path: str, method: str) -> str:
    low = path.lower()
    for needle, label in _SENSITIVITY_HINTS:
        if needle in low:
            return label
    return "admin_action" if method == "DELETE" else "internal"


def _template_fix(f: dict[str, Any], cfg: dict) -> str:
    r = f["route"]
    fw, rule = r["framework"], f["rule_id"]
    src = r.get("source", "")
    auth_dep = (cfg["auth"]["python_dependencies"] or ["get_current_user"])[0]
    role_dep = (cfg["roles"]["python_dependencies"] or ["require_admin"])[0]
    id_param = (r.get("id_params") or ["id"])[0]
    resource = id_param[:-3] if id_param.endswith("_id") else "record"
    user_var = (r.get("user_vars") or ["user"])[0]

    if fw == "fastapi":
        if rule in {"GC001", "GC006"}:
            return (f"from .auth import {auth_dep}\n\n"
                    f"# add the dependency to the handler signature\n"
                    f"def {r['handler']}(..., user: User = Depends({auth_dep})):\n    ...")
        if rule == "GC005":
            return (f"# Option 1 (preferred): do not register the debug router in production\n"
                    f"if settings.ENV == \"dev\":\n    app.include_router(debug.router)\n\n"
                    f"# Option 2: admin-only\n@router.get(\"{r['path']}\", dependencies=[Depends({role_dep})])")
        if rule == "GC002":
            return f"@router.{r['method'].lower()}(\"{r['path']}\", dependencies=[Depends({role_dep})])\ndef {r['handler']}(...):\n    ..."
        return (f"{resource} = db.get_{resource}({id_param})\n"
                f"if {resource} is None or {resource}.owner_id != {user_var}.id:\n"
                f"    # 404 (not 403) so attackers cannot discover which IDs exist\n"
                f"    raise HTTPException(status_code=404, detail=\"Not found\")")
    if fw == "flask":
        dec = (cfg["roles"]["python_decorators"] if rule == "GC002" else cfg["auth"]["python_decorators"]) or ["login_required"]
        if rule in {"GC003", "GC004"}:
            return (f"{resource} = {resource.capitalize()}.query.get_or_404({id_param})\n"
                    f"if {resource}.owner_id != current_user.id:\n    abort(404)")
        return f"@app.route(\"{r['path']}\", methods=[\"{r['method']}\"])\n@{dec[0]}\ndef {r['handler']}(...):\n    ..."
    mw = (cfg["roles"]["express_middleware"] if rule == "GC002" else cfg["auth"]["express_middleware"]) or ["authenticate"]
    if rule in {"GC003", "GC004"}:
        return (f"const {resource} = await {resource.capitalize()}.findById(req.params.{id_param});\n"
                f"if (!{resource} || {resource}.ownerId !== req.user.id) {{\n  return res.status(404).json({{ error: 'Not found' }});\n}}")
    extra = "('admin')" if rule == "GC002" else ""
    return f"router.{r['method'].lower()}('{r['path']}', {mw[0]}{extra}, handler);"


def template_review(f: dict[str, Any], cfg: dict) -> dict[str, Any]:
    r = f["route"]
    rule = f["rule_id"]
    sens = _sensitivity(r["path"], r["method"])
    scenarios = {
        "GC001": f"An unauthenticated client calls {r['method']} {r['path']} directly and receives a normal response.",
        "GC002": f"A regular customer account calls {r['method']} {r['path']} and performs an action meant only for administrators.",
        "GC003": f"A signed-in user changes `{(r.get('id_params') or ['id'])[0]}` in the URL to another customer's ID and reads or changes their record.",
        "GC004": f"The read path is protected, but {r['method']} {r['path']} lets a user modify another customer's record by changing the ID.",
        "GC005": f"Anyone who guesses {r['path']} can read internal configuration, which may include credentials.",
        "GC006": "A request that reaches the service without passing through the gateway (internal network, misrouting) bypasses authentication.",
    }
    impact = {
        "pii": "customers' personal details (names, emails, phone numbers, addresses)",
        "financial": "orders, invoices or payment data",
        "admin_action": "an administrative or destructive action",
        "secrets": "internal configuration and credentials",
        "internal": "internal data",
    }[sens]
    why = {
        "GC001": f"No sign-in is required, so anyone who finds this URL can reach {impact}.",
        "GC002": f"The route only checks that someone is signed in, so every customer account can trigger {impact}.",
        "GC003": f"IDs in URLs are easy to guess or enumerate; without an ownership check one customer can reach another customer's {impact}.",
        "GC004": f"The same resource is protected on one method but not another, which is how {impact} leaks in practice: the team believes it is protected.",
        "GC005": f"Debug endpoints are a favourite first target because they often expose {impact}.",
        "GC006": f"Defence in depth is missing: if the gateway is bypassed, {impact} is exposed.",
    }
    return {
        "source": "template",
        "verdict": "likely_vulnerable",
        "data_sensitivity": sens,
        "confidence": 70,
        "explanation": f"{why.get(rule, f['message'])} This maps to {f.get('owasp', 'the OWASP API Top 10')}.",
        "abuse_scenario": scenarios.get(rule, "An attacker calls this endpoint without the expected permission."),
        "suggested_fix": _template_fix(f, cfg),
    }


# ----------------------------------------------------------------------------- claude
def _claude_available() -> bool:
    try:
        import anthropic  # noqa: F401
    except ImportError:
        return False
    return bool(os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN")
                or (Path.home() / ".config" / "anthropic").exists())


def claude_review(f: dict[str, Any], cfg: dict) -> Optional[dict[str, Any]]:
    """Ask Claude for a review. Returns None on refusal or any API problem."""
    import anthropic

    AIReview = _model_classes()
    r = f["route"]
    conventions = {
        "auth_helpers": cfg["auth"], "role_helpers": cfg["roles"], "ownership_helpers": cfg["ownership"],
    }
    user_msg = (
        f"<finding rule=\"{f['rule_id']}\" severity=\"{f['severity']}\">{f['title']}: {f['message']}</finding>\n"
        f"<route>{json.dumps({k: r[k] for k in ('framework', 'method', 'path', 'file', 'line', 'auth', 'roles', 'ownership', 'ownership_evidence', 'path_params')})}</route>\n"
        f"<conventions>{json.dumps(conventions)}</conventions>\n"
        f"<handler_source>\n{r.get('source', '')}\n</handler_source>"
    )
    ai_cfg = cfg.get("ai", {})
    client = anthropic.Anthropic()
    try:
        response = client.beta.messages.parse(
            model=ai_cfg.get("model", "claude-opus-5-5"),
            max_tokens=16000,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            output_config={"effort": ai_cfg.get("effort", "medium")},
            system=SYSTEM_PROMPT,
            messages=[{"role": "user", "content": user_msg}],
            output_format=AIReview,
        )
    except anthropic.AuthenticationError:
        return None
    except anthropic.RateLimitError:
        return None
    except anthropic.APIStatusError:
        return None
    except anthropic.APIConnectionError:
        return None
    if response.stop_reason == "refusal" or response.parsed_output is None:
        return None
    out = response.parsed_output.model_dump()
    out["source"] = f"claude:{response.model}"
    return out


# ----------------------------------------------------------------------------- cache + entry point
class Reviewer:
    def __init__(self, cfg: dict, mode: str = "auto", cache_dir: Optional[Path] = None):
        self.cfg = cfg
        if mode == "auto":
            mode = "claude" if _claude_available() else "template"
        self.mode = mode
        cache_rel = cfg.get("ai", {}).get("cache_file", ".gatecheck/ai-cache.json")
        self.cache_path = (cache_dir or Path.cwd()) / cache_rel
        self.cache: dict[str, Any] = {}
        if self.cache_path.exists():
            try:
                self.cache = json.loads(self.cache_path.read_text())
            except json.JSONDecodeError:
                self.cache = {}

    def _key(self, f: dict[str, Any]) -> str:
        raw = f"{f['rule_id']}|{f['route']['key']}|{f['route'].get('source', '')}"
        return hashlib.sha256(raw.encode()).hexdigest()[:16]

    def review(self, f: dict[str, Any]) -> dict[str, Any]:
        if self.mode == "off":
            return template_review(f, self.cfg)
        key = self._key(f)
        if self.mode == "claude":
            if key in self.cache:
                return self.cache[key]
            result = claude_review(f, self.cfg)
            if result is not None:
                self.cache[key] = result
                self._save()
                return result
            fallback = template_review(f, self.cfg)
            fallback["note"] = "Claude review unavailable; showing built-in guidance."
            return fallback
        return template_review(f, self.cfg)

    def _save(self) -> None:
        self.cache_path.parent.mkdir(parents=True, exist_ok=True)
        self.cache_path.write_text(json.dumps(self.cache, indent=2))

    def review_all(self, report: dict[str, Any]) -> None:
        for f in report["findings"]:
            if f["status"] == "open":
                f["ai"] = self.review(f)
