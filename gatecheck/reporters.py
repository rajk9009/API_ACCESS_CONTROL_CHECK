"""Report writers: JSON, SARIF 2.1.0, Markdown (PR comment) and console."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from . import __version__

SARIF_LEVEL = {"critical": "error", "high": "error", "medium": "warning", "low": "note", "info": "note"}
SEV_ICON = {"critical": "🔴", "high": "🟠", "medium": "🟡", "low": "🔵", "info": "⚪"}
VERIFY_LABEL = {"confirmed": "✅ Exploit confirmed", "not_reproduced": "➖ Not reproduced",
                "inconclusive": "❔ Inconclusive", "skipped": "⏭ Skipped", "error": "⚠️ Error"}


def write_json(report: dict[str, Any], path: str) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(report, indent=2) + "\n")


def to_sarif(report: dict[str, Any]) -> dict[str, Any]:
    rules = [{
        "id": rid,
        "name": meta["title"].replace(" ", ""),
        "shortDescription": {"text": meta["title"]},
        "fullDescription": {"text": meta["description"]},
        "helpUri": "https://owasp.org/API-Security/editions/2023/en/0x11-t10/",
        "properties": {"tags": ["security", "access-control", meta["cwe"].split(":")[0]]},
    } for rid, meta in report["rules"].items()]
    results = []
    for f in report["findings"]:
        if f["status"] != "open":
            continue
        r = f["route"]
        results.append({
            "ruleId": f["rule_id"],
            "level": SARIF_LEVEL[f["severity"]],
            "message": {"text": f"{f['message']} Fix: {f['recommendation']}"},
            "locations": [{"physicalLocation": {
                "artifactLocation": {"uri": r["file"]},
                "region": {"startLine": r["line"], "endLine": r["end_line"]},
            }}],
            "partialFingerprints": {"gatecheck/v1": f["id"]},
            "properties": {"security-severity": {"critical": "9.5", "high": "8.0", "medium": "5.5", "low": "3.0", "info": "1.0"}[f["severity"]]},
        })
    return {
        "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
        "version": "2.1.0",
        "runs": [{
            "tool": {"driver": {"name": "GateCheck", "version": __version__,
                                "informationUri": "https://github.com/", "rules": rules}},
            "results": results,
        }],
    }


def write_sarif(report: dict[str, Any], path: str) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(to_sarif(report), indent=2) + "\n")


def to_markdown(report: dict[str, Any], new_only: bool = False) -> str:
    st = report["stats"]
    findings = [f for f in report["findings"] if f["status"] == "open" and (f["is_new"] or not new_only)]
    title = "new access-control issue(s) in this PR" if new_only else "open access-control issue(s)"
    lines = ["<!-- gatecheck-report -->", "## 🛡️ GateCheck: API access control review", ""]
    if not findings:
        lines += [f"✅ No {'new ' if new_only else ''}access-control issues found across **{st['routes']}** routes.", ""]
    else:
        sev = st["by_severity"]
        lines += [
            f"**{len(findings)} {title}** across {st['routes']} routes "
            f"({SEV_ICON['critical']} {sev['critical']} critical · {SEV_ICON['high']} {sev['high']} high · "
            f"{SEV_ICON['medium']} {sev['medium']} medium)", "",
            "| Severity | Issue | Endpoint | Location | Verified |",
            "|---|---|---|---|---|",
        ]
        for f in findings:
            r = f["route"]
            v = VERIFY_LABEL.get((f.get("verification") or {}).get("status"), "Not run")
            lines.append(f"| {SEV_ICON[f['severity']]} {f['severity']} | {f['title']} | `{r['method']} {r['path']}` | "
                         f"`{r['file']}:{r['line']}` | {v} |")
        lines.append("")
        for f in findings[:10]:
            r = f["route"]
            ai = f.get("ai") or {}
            lines += [f"<details><summary><b>{f['rule_id']}</b> {r['method']} {r['path']}: {f['title']}</summary>", "",
                      f"{ai.get('explanation') or f['message']}", ""]
            if ai.get("abuse_scenario"):
                lines += [f"**How it could be abused:** {ai['abuse_scenario']}", ""]
            lines += [f"**Fix:** {f['recommendation']}", ""]
            if ai.get("suggested_fix"):
                lang = "javascript" if r["framework"] == "express" else "python"
                lines += [f"```{lang}", ai["suggested_fix"], "```", ""]
            lines += [f"_{f['owasp']} · {f['cwe']}_", "", "</details>", ""]
    if st.get("suppressed"):
        lines.append(f"<sub>{st['suppressed']} finding(s) suppressed with a documented reason.</sub>")
    lines.append("<sub>To suppress a reviewed false positive, add `# gatecheck: ignore[GC00X] reason` above the route.</sub>")
    return "\n".join(lines) + "\n"


def write_markdown(report: dict[str, Any], path: str, new_only: bool = False) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(to_markdown(report, new_only))


def print_console(report: dict[str, Any]) -> None:
    from rich.console import Console
    from rich.table import Table

    console = Console()
    st = report["stats"]
    console.print(f"\n[bold]GateCheck[/] · {report['project']} · {st['routes']} routes "
                  f"({', '.join(st['frameworks']) or 'none'}) scanned in {report['duration_ms']} ms\n")
    for w in report.get("warnings", []):
        console.print(f"[yellow]warning:[/] {w}")
    table = Table(show_lines=False, header_style="bold")
    for col in ("Sev", "Rule", "Endpoint", "Location", "Verified", "New"):
        table.add_column(col)
    colors = {"critical": "red", "high": "dark_orange", "medium": "yellow", "low": "blue", "info": "white"}
    for f in report["findings"]:
        r = f["route"]
        if f["status"] != "open":
            continue
        v = (f.get("verification") or {}).get("status", "-")
        table.add_row(f"[{colors[f['severity']]}]{f['severity']}[/]", f["rule_id"], f"{r['method']} {r['path']}",
                      f"{r['file']}:{r['line']}", v, "yes" if f["is_new"] else "")
    console.print(table)
    console.print(f"\n[bold]{st['open_findings']}[/] open · {st.get('confirmed', 0)} confirmed exploitable · "
                  f"{st['suppressed']} suppressed · {st['new_findings']} new\n")
