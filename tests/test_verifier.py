"""Dynamic verification against the ShopNest app (in-process, no network)."""
import importlib
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from gatecheck.ai_reviewer import Reviewer
from gatecheck.config import load_config
from gatecheck.scanner import scan
from gatecheck.verifier import VerificationError, Verifier, mask

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture()
def verified():
    # fresh in-memory data for every test
    import sample_app.shopnest.db as db
    importlib.reload(db)
    import sample_app.shopnest.main as main
    importlib.reload(main)
    cfg = load_config(ROOT / ".gatecheck.yml")
    report, _ = scan(ROOT, cfg)
    with TestClient(main.app) as client:
        Verifier(cfg, client=client).verify_all(report)
    return {f["route"]["key"]: f for f in report["findings"]}


@pytest.mark.parametrize("key", [
    "GET /api/orders/{order_id}",
    "GET /api/users/{user_id}/profile",
    "PUT /api/invoices/{invoice_id}",
    "DELETE /api/users/{user_id}",
    "GET /api/admin/users",
    "GET /api/admin/reports/revenue",
    "GET /api/debug/config",
])
def test_real_flaws_are_confirmed(verified, key):
    assert verified[key]["verification"]["status"] == "confirmed", verified[key]["verification"]


def test_false_positive_is_not_reproduced(verified):
    v = verified["GET /api/orders/{order_id}/tracking"]["verification"]
    assert v["status"] == "not_reproduced"
    assert v["evidence"][-1]["status"] == 404


def test_suppressed_findings_are_not_attacked(verified):
    assert verified["GET /api/products"]["verification"] is None


def test_secrets_are_masked_in_evidence(verified):
    excerpt = verified["GET /api/debug/config"]["verification"]["evidence"][0]["response_excerpt"]
    assert "sk_demo_51HxFAKE" not in excerpt
    assert mask('"api_key": "abcdef123"') == '"api_key": "ab*******"'


def test_refuses_non_allowlisted_hosts():
    cfg = load_config(ROOT / ".gatecheck.yml")
    cfg["verify"]["base_url"] = "https://api.example.com"
    with pytest.raises(VerificationError):
        Verifier(cfg)


def test_get_only_by_default():
    cfg = load_config(None)
    cfg["verify"]["identities"] = {}
    v = Verifier(cfg, client=None)
    out = v.verify({"rule_id": "GC002", "route": {"method": "DELETE", "path": "/x", "key": "DELETE /x", "path_params": []}})
    assert out["status"] == "skipped"


def test_template_review_without_network():
    cfg = load_config(ROOT / ".gatecheck.yml")
    report, _ = scan(ROOT, cfg)
    Reviewer(cfg, mode="template").review_all(report)
    f = next(x for x in report["findings"] if x["rule_id"] == "GC003")
    assert f["ai"]["source"] == "template"
    assert "owner_id" in f["ai"]["suggested_fix"]
