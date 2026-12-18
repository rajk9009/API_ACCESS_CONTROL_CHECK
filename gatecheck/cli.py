"""Command line interface.

    gatecheck scan [PATH]          static scan (+ AI review) -> JSON / SARIF / Markdown
    gatecheck verify               replay requests against a test environment
    gatecheck baseline             accept current findings so CI only flags new ones
    gatecheck serve                open the dashboard
    gatecheck qa ...               security QA: stories -> reviewed test cases -> runs, coverage, defects
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__
from .ai_reviewer import Reviewer
from .config import load_config
from .qa.cli import add_parser as add_qa_parser
from .reporters import print_console, write_json, write_markdown, write_sarif
from .scanner import recompute_stats, scan, should_fail, write_baseline
from .verifier import VerificationError, Verifier

DEFAULT_REPORT = "gatecheck-report.json"


def _cmd_scan(a: argparse.Namespace) -> int:
    cfg = load_config(a.config)
    report, _ = scan(a.path, cfg, baseline=a.baseline)
    if a.ai != "off":
        Reviewer(cfg, mode=a.ai).review_all(report)
    recompute_stats(report)
    report["config_path"] = str(Path(a.config).resolve()) if a.config else None
    write_json(report, a.out)
    if a.sarif:
        write_sarif(report, a.sarif)
    if a.markdown:
        write_markdown(report, a.markdown, new_only=a.new_only)
    if not a.quiet:
        print_console(report)
        print(f"Report written to {a.out}")
    return 1 if should_fail(report, a.fail_on, a.new_only) else 0


def _load_report(path: str) -> dict:
    p = Path(path)
    if not p.exists():
        sys.exit(f"Report {path} not found. Run `gatecheck scan` first.")
    return json.loads(p.read_text())


def _cmd_verify(a: argparse.Namespace) -> int:
    cfg = load_config(a.config)
    report = _load_report(a.report)
    try:
        Verifier(cfg).verify_all(report, only=a.finding)
    except VerificationError as exc:
        sys.exit(str(exc))
    recompute_stats(report)
    write_json(report, a.report)
    if a.markdown:
        write_markdown(report, a.markdown)
    print_console(report)
    return 0


def _cmd_baseline(a: argparse.Namespace) -> int:
    n = write_baseline(_load_report(a.report), a.out)
    print(f"Baseline with {n} accepted finding(s) written to {a.out}")
    return 0


def _cmd_serve(a: argparse.Namespace) -> int:
    import uvicorn

    from .server import create_app

    app = create_app(report_path=a.report, config_path=a.config, scan_path=a.path, ai_mode=a.ai, qa_project=a.qa_project)
    print(f"GateCheck dashboard: http://{a.host}:{a.port}")
    uvicorn.run(app, host=a.host, port=a.port, log_level="warning")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="gatecheck", description="Find API routes with missing sign-in or permission checks.")
    p.add_argument("--version", action="version", version=f"gatecheck {__version__}")
    sub = p.add_subparsers(dest="command", required=True)

    s = sub.add_parser("scan", help="Static scan of a code base")
    s.add_argument("path", nargs="?", default=".")
    s.add_argument("--config", default=".gatecheck.yml")
    s.add_argument("--out", default=DEFAULT_REPORT)
    s.add_argument("--sarif")
    s.add_argument("--markdown")
    s.add_argument("--baseline", help="Baseline file; findings in it are marked as not new")
    s.add_argument("--new-only", action="store_true", help="Only new findings count toward --fail-on and the PR comment")
    s.add_argument("--fail-on", choices=["none", "info", "low", "medium", "high", "critical"], default="none")
    s.add_argument("--ai", choices=["auto", "claude", "openai", "template", "off"], default="auto",
                   help="auto: use ai.provider from config if its key is set; claude / openai: force a provider")
    s.add_argument("--quiet", action="store_true")
    s.set_defaults(func=_cmd_scan)

    v = sub.add_parser("verify", help="Prove findings against a local/staging deployment")
    v.add_argument("--config", default=".gatecheck.yml")
    v.add_argument("--report", default=DEFAULT_REPORT)
    v.add_argument("--finding", help="Verify a single finding id")
    v.add_argument("--markdown")
    v.set_defaults(func=_cmd_verify)

    b = sub.add_parser("baseline", help="Accept current findings so CI only flags new ones")
    b.add_argument("--report", default=DEFAULT_REPORT)
    b.add_argument("--out", default=".gatecheck/baseline.json")
    b.set_defaults(func=_cmd_baseline)

    d = sub.add_parser("serve", help="Run the dashboard")
    d.add_argument("--report", default=DEFAULT_REPORT)
    d.add_argument("--config", default=".gatecheck.yml")
    d.add_argument("--path", default=".", help="Code base to rescan from the dashboard")
    d.add_argument("--ai", choices=["auto", "claude", "openai", "template", "off"], default="auto")
    d.add_argument("--host", default="127.0.0.1")
    d.add_argument("--port", type=int, default=8700)
    d.add_argument("--qa-project", default="qa/reporthub", help="QA project folder shown on the QA screens")
    d.set_defaults(func=_cmd_serve)

    add_qa_parser(sub)

    st = sub.add_parser("ai-status", help="Show which AI provider would be used and whether its key is set")
    st.add_argument("--config", default=".gatecheck.yml")
    st.set_defaults(func=_cmd_ai_status)
    return p


def _cmd_ai_status(a: argparse.Namespace) -> int:
    from .llm import status
    s = status(load_config(a.config).get("ai", {}))
    print(f"Preferred provider (ai.provider / GATECHECK_AI_PROVIDER): {s['preferred']}")
    print(f"--ai auto would use: {s['auto_choice'] or 'built-in guidance (no AI, nothing leaves this machine)'}")
    for name, p in s["providers"].items():
        extra = "ai" if name == "anthropic" else "openai"
        sdk = "installed" if p["sdk_installed"] else f'not installed (pip install -e ".[{extra}]")'
        key = "set" if p["key_found"] else "not set"
        print(f"  {name:9} model={p['model']:18} key ${p['api_key_env']}: {key:8} SDK: {sdk}")
    return 0


def main(argv: list[str] | None = None) -> int:
    from .llm import load_dotenv
    load_dotenv(Path.cwd() / ".env")
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
