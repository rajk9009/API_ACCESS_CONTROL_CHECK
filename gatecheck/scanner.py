"""Scan orchestration: discover routes, run rules, apply baseline, build the report."""
from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from . import __version__
from .models import SEVERITY_ORDER, Finding
from .parsers import discover_routes
from .rules import RULES, evaluate, is_public


def load_baseline(path: Optional[str]) -> set[str]:
    if not path or not Path(path).exists():
        return set()
    data = json.loads(Path(path).read_text())
    return set(data.get("fingerprints", []))


def write_baseline(report: dict[str, Any], path: str) -> int:
    ids = sorted(f["id"] for f in report["findings"] if f["status"] == "open")
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps({"tool": "gatecheck", "fingerprints": ids}, indent=2) + "\n")
    return len(ids)


def scan(root: str | Path, cfg: dict, baseline: Optional[str] = None) -> tuple[dict[str, Any], list[Finding]]:
    start = time.perf_counter()
    root = Path(root).resolve()
    routes, warnings = discover_routes(root, cfg)
    findings = evaluate(routes, cfg)
    known = load_baseline(baseline)
    for f in findings:
        f.is_new = f.id not in known
    findings.sort(key=lambda f: (-SEVERITY_ORDER[f.severity], f.route.path, f.route.method))
    report = build_report(root, cfg, routes, findings, warnings, time.perf_counter() - start, bool(known))
    return report, findings


def build_report(root: Path, cfg: dict, routes, findings: list[Finding], warnings, duration: float, has_baseline: bool) -> dict[str, Any]:
    open_f = [f for f in findings if f.status == "open"]
    by_sev = {s: 0 for s in SEVERITY_ORDER}
    for f in open_f:
        by_sev[f.severity] += 1
    route_dicts = []
    for r in routes:
        d = r.to_dict()
        d["public"] = is_public(r, cfg)
        route_dicts.append(d)
    return {
        "tool": "gatecheck",
        "version": __version__,
        "project": cfg.get("project", "API"),
        "root": str(root),
        "scanned_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "duration_ms": round(duration * 1000, 1),
        "has_baseline": has_baseline,
        "rules": RULES,
        "stats": {
            "routes": len(routes),
            "frameworks": sorted({r.framework for r in routes}),
            "authenticated": sum(1 for r in routes if r.authenticated),
            "role_checked": sum(1 for r in routes if r.roles),
            "ownership_checked": sum(1 for r in routes if r.ownership),
            "public": sum(1 for d in route_dicts if d["public"]),
            "open_findings": len(open_f),
            "new_findings": sum(1 for f in open_f if f.is_new),
            "suppressed": sum(1 for f in findings if f.status == "suppressed"),
            "by_severity": by_sev,
        },
        "warnings": warnings,
        "routes": route_dicts,
        "findings": [f.to_dict() for f in findings],
    }


def recompute_stats(report: dict[str, Any]) -> None:
    """Refresh counters after verification or AI review changes a report in place."""
    open_f = [f for f in report["findings"] if f["status"] == "open"]
    by_sev = {s: 0 for s in SEVERITY_ORDER}
    for f in open_f:
        by_sev[f["severity"]] += 1
    st = report["stats"]
    st["open_findings"] = len(open_f)
    st["new_findings"] = sum(1 for f in open_f if f["is_new"])
    st["by_severity"] = by_sev
    st["confirmed"] = sum(1 for f in open_f if (f.get("verification") or {}).get("status") == "confirmed")
    st["not_reproduced"] = sum(1 for f in open_f if (f.get("verification") or {}).get("status") == "not_reproduced")


def should_fail(report: dict[str, Any], fail_on: Optional[str], new_only: bool) -> bool:
    if not fail_on or fail_on == "none":
        return False
    threshold = SEVERITY_ORDER[fail_on]
    for f in report["findings"]:
        if f["status"] != "open" or (new_only and not f["is_new"]):
            continue
        if SEVERITY_ORDER[f["severity"]] >= threshold:
            return True
    return False
