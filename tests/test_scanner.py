"""Static analysis tests: parsers + rules against the bundled sample code."""
from pathlib import Path

import pytest

from gatecheck.config import load_config
from gatecheck.parsers import discover_routes
from gatecheck.reporters import to_markdown, to_sarif
from gatecheck.scanner import scan, should_fail, write_baseline

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def shopnest():
    cfg = load_config(ROOT / ".gatecheck.yml")
    report, findings = scan(ROOT, cfg)
    return cfg, report, {(f.rule_id, f.route.key): f for f in findings}


def test_fastapi_routes_resolve_include_prefixes(shopnest):
    _, report, _ = shopnest
    keys = {r["key"] for r in report["routes"]}
    assert "GET /api/orders/{order_id}" in keys
    assert "PUT /api/invoices/{invoice_id}" in keys
    assert "GET /api/admin/reports/revenue" in keys
    assert report["stats"]["routes"] == 17  # includes the receipt endpoint added in PR #1


def test_every_planted_flaw_is_found(shopnest):
    _, _, by_key = shopnest
    expected = {
        ("GC003", "GET /api/orders/{order_id}"),
        ("GC003", "GET /api/users/{user_id}/profile"),
        ("GC004", "PUT /api/invoices/{invoice_id}"),
        ("GC002", "DELETE /api/users/{user_id}"),
        ("GC002", "GET /api/admin/users"),
        ("GC001", "GET /api/admin/reports/revenue"),
        ("GC005", "GET /api/debug/config"),
    }
    assert expected <= set(by_key)


def test_safe_routes_are_not_flagged(shopnest):
    _, _, by_key = shopnest
    flagged = {k for _, k in by_key}
    for safe in ["GET /api/invoices/{invoice_id}", "GET /api/orders", "GET /api/users/me",
                 "POST /api/admin/refunds", "DELETE /api/admin/users/{user_id}", "GET /health", "POST /api/auth/login"]:
        assert safe not in flagged, safe


def test_suppression_comment_is_honoured(shopnest):
    _, _, by_key = shopnest
    f = by_key[("GC001", "GET /api/products")]
    assert f.status == "suppressed"
    assert "catalogue" in f.suppression_reason


def test_config_can_teach_scanner_about_scoped_repository():
    cfg = load_config(ROOT / ".gatecheck.yml")
    cfg["ownership"]["functions"].append("for_user")
    _, findings = scan(ROOT, cfg)
    assert not any(f.route.key == "GET /api/orders/{order_id}/tracking" for f in findings)


def test_flask_example():
    cfg = load_config(None)
    cfg["include"] = ["examples/flask_legacy"]
    routes, _ = discover_routes(ROOT, cfg)
    by_key = {r.key: r for r in routes}
    assert by_key["GET /patients/{patient_id}"].auth == ["login_required"]
    assert by_key["GET /documents/{doc_id}"].ownership
    assert by_key["GET /api/admin/audit-log"].auth == []
    assert by_key["POST /api/admin/users/{user_id}/reset-password"].roles == ["admin_required"]
    report, _ = scan(ROOT, cfg)
    rules = {(f["rule_id"], f["route"]["key"]) for f in report["findings"]}
    assert ("GC003", "GET /patients/{patient_id}") in rules
    assert ("GC001", "GET /api/admin/audit-log") in rules


def test_express_example():
    cfg = load_config(None)
    cfg["include"] = ["examples/express_api"]
    routes, _ = discover_routes(ROOT, cfg)
    by_key = {r.key: r for r in routes}
    assert "GET /payments/{paymentId}" in by_key
    assert by_key["GET /payments/{paymentId}/receipt"].ownership
    assert by_key["DELETE /payments/{paymentId}"].roles == ["requireRole"]
    assert not any(k.endswith("Authorization") for k in by_key)  # req.get('Authorization') is not a route
    report, _ = scan(ROOT, cfg)
    rules = {(f["rule_id"], f["route"]["key"]) for f in report["findings"]}
    # sibling DELETE requires a role, so the unchecked GET is reported as inconsistent (GC004)
    assert {("GC003", "GET /payments/{paymentId}"), ("GC004", "GET /payments/{paymentId}")} & rules
    assert ("GC002", "POST /admin/payouts") in rules
    assert ("GC001", "GET /status") not in rules  # default public health/status route
    assert ("GC005", "GET /internal/metrics") in rules or ("GC001", "GET /internal/metrics") in rules


def test_baseline_marks_only_new_findings(tmp_path):
    cfg = load_config(ROOT / ".gatecheck.yml")
    report, _ = scan(ROOT, cfg)
    base = tmp_path / "baseline.json"
    write_baseline(report, str(base))
    again, _ = scan(ROOT, cfg, baseline=str(base))
    assert again["stats"]["new_findings"] == 0
    assert not should_fail(again, "high", new_only=True)
    assert should_fail(again, "high", new_only=False)


def test_reporters(shopnest):
    _, report, _ = shopnest
    sarif = to_sarif(report)
    assert sarif["version"] == "2.1.0"
    assert len(sarif["runs"][0]["results"]) == report["stats"]["open_findings"]
    md = to_markdown(report)
    assert "GateCheck" in md and "/api/orders/{order_id}" in md
