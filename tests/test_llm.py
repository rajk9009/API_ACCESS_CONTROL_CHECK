"""Provider switching (Claude or GPT). Uses stand-in SDK clients, so no network calls and no keys are needed."""
import sys
import types
from types import SimpleNamespace

import pytest

from gatecheck import llm
from gatecheck.ai_reviewer import Reviewer
from gatecheck.config import load_config
from gatecheck.qa.requirements import read_requirements

KEYS = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "OPENAI_API_KEY", "GATECHECK_AI_PROVIDER", "MY_GPT_KEY")


@pytest.fixture(autouse=True)
def clean_env(monkeypatch, tmp_path):
    for k in KEYS:
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(llm.Path, "home", lambda: tmp_path)   # hide any real `ant auth login` profile


def fake_openai(monkeypatch, parsed=None, refusal=None):
    """Install a stand-in `openai` module and record how it was called."""
    calls = {}
    mod = types.ModuleType("openai")

    class OpenAIError(Exception): ...
    class APIError(OpenAIError): ...
    class APIStatusError(APIError): ...
    class AuthenticationError(APIStatusError): ...
    class RateLimitError(APIStatusError): ...
    class APIConnectionError(APIError): ...

    class Completions:
        def parse(self, **kw):
            calls["parse"] = kw
            obj = kw["response_format"].model_validate(parsed) if parsed is not None else None
            msg = SimpleNamespace(parsed=obj, refusal=refusal)
            return SimpleNamespace(choices=[SimpleNamespace(message=msg)], model=kw["model"])

    class OpenAI:
        def __init__(self, **kw):
            calls["client"] = kw
            self.chat = SimpleNamespace(completions=Completions())

    for c in (OpenAIError, APIError, APIStatusError, AuthenticationError, RateLimitError, APIConnectionError, OpenAI):
        setattr(mod, c.__name__, c)
    monkeypatch.setitem(sys.modules, "openai", mod)
    return calls


def finding():
    route = {"framework": "fastapi", "method": "GET", "path": "/api/orders/{order_id}", "file": "x.py", "line": 1,
             "auth": True, "roles": [], "ownership": False, "ownership_evidence": [], "path_params": ["order_id"],
             "id_params": ["order_id"], "user_vars": ["user"], "handler": "get_order", "key": "GET /api/orders/{order_id}",
             "source": "def get_order(order_id, user=Depends(get_current_user)):\n    return db.get_order(order_id)"}
    return {"rule_id": "GC003", "severity": "high", "title": "BOLA", "message": "No ownership check", "route": route,
            "owasp": "API1:2023", "status": "open"}


REVIEW = {"verdict": "likely_vulnerable", "data_sensitivity": "financial", "confidence": 90,
          "explanation": "e", "abuse_scenario": "a", "suggested_fix": "f"}


def test_choose_auto_prefers_config_then_falls_back(monkeypatch):
    fake_openai(monkeypatch)
    cfg = {"provider": "anthropic"}
    assert llm.choose("auto", cfg) is None                    # no keys anywhere -> built-in mode
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    assert llm.choose("auto", cfg) == "openai"                # preferred has no key, so the other one
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    assert llm.choose("auto", cfg) == "anthropic"
    monkeypatch.setenv("GATECHECK_AI_PROVIDER", "openai")
    assert llm.choose("auto", cfg) == "openai"                # environment overrides the config
    assert llm.choose("claude", cfg) == "anthropic" and llm.choose("gpt", cfg) == "openai"


def test_provider_settings_new_and_legacy_layouts(monkeypatch):
    assert llm.provider_cfg({"openai": {"model": "gpt-x", "api_key_env": "MY_GPT_KEY"}}, "openai")["api_key_env"] == "MY_GPT_KEY"
    assert llm.provider_cfg({"model": "claude-old", "anthropic": {"model": "claude-opus-5-5"}}, "anthropic")["model"] == "claude-old"
    cfg = load_config(None)["ai"]
    assert llm.provider_cfg(cfg, "anthropic")["model"] == "claude-opus-5-5"
    monkeypatch.setenv("OPENAI_API_KEY", "sk-secret-value")
    s = llm.status(cfg)
    assert s["providers"]["openai"]["key_found"] is True
    assert "sk-secret-value" not in str(s)                     # status never exposes key values


def test_dotenv_loads_without_overriding_or_blanks(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    env.write_text("OPENAI_API_KEY=sk-from-file\nANTHROPIC_API_KEY=\n# comment\nGATECHECK_AI_PROVIDER=openai\n")
    monkeypatch.setenv("GATECHECK_AI_PROVIDER", "anthropic")
    import os
    assert llm.load_dotenv(env) == ["OPENAI_API_KEY"]
    assert os.environ["OPENAI_API_KEY"] == "sk-from-file"
    assert "ANTHROPIC_API_KEY" not in os.environ              # blank values never shadow `ant auth login`
    assert os.environ["GATECHECK_AI_PROVIDER"] == "anthropic"  # existing variables win
    monkeypatch.delenv("OPENAI_API_KEY")


def test_code_review_with_openai_uses_configured_key_and_model(monkeypatch, tmp_path):
    calls = fake_openai(monkeypatch, parsed=REVIEW)
    monkeypatch.setenv("MY_GPT_KEY", "sk-test")
    cfg = load_config(None)
    cfg["ai"].update(provider="openai", openai={"model": "gpt-test", "api_key_env": "MY_GPT_KEY", "base_url": ""})
    r = Reviewer(cfg, mode="auto", cache_dir=tmp_path)
    assert r.provider == "openai"
    out = r.review(finding())
    assert out["source"] == "openai:gpt-test" and out["data_sensitivity"] == "financial"
    assert calls["client"] == {"api_key": "sk-test"}
    assert calls["parse"]["messages"][0]["role"] == "system"
    assert "get_order" in calls["parse"]["messages"][1]["content"]


def test_openai_refusal_falls_back_to_built_in(monkeypatch, tmp_path):
    fake_openai(monkeypatch, parsed=None, refusal="I can't help with that")
    cfg = load_config(None)
    r = Reviewer(cfg, mode="openai", cache_dir=tmp_path)
    out = r.review(finding())
    assert out["source"] == "template" and "GPT review unavailable" in out["note"]


def test_code_review_with_claude_sends_fallbacks_and_effort(monkeypatch, tmp_path):
    import anthropic
    calls = {}

    class Messages:
        def parse(self, **kw):
            calls.update(kw)
            return SimpleNamespace(stop_reason="end_turn", model=kw["model"],
                                   parsed_output=kw["output_format"].model_validate(REVIEW))

    class FakeAnthropic:
        def __init__(self, **kw):
            calls["client"] = kw
            self.beta = SimpleNamespace(messages=Messages())

    monkeypatch.setattr(anthropic, "Anthropic", FakeAnthropic)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    out = Reviewer(load_config(None), mode="claude", cache_dir=tmp_path).review(finding())
    assert out["source"] == "claude:claude-opus-5-5"
    assert calls["fallbacks"] == "default" and calls["output_config"] == {"effort": "medium"}
    assert calls["client"] == {"api_key": "test-key"}


def test_qa_reader_with_openai(monkeypatch):
    rule = {"story": "US-02", "text": "Managers can approve reports.", "action": "approve", "roles": ["manager"],
            "effect": "allow", "tenant": "own", "author": "any", "state": "submitted"}
    calls = fake_openai(monkeypatch, parsed={"rules": [rule], "questions": []})
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    openapi = {"paths": {"/api/reports/{id}/approve": {"post": {"operationId": "approve_report"}}}}
    out = read_requirements("## US-02 Approve\n- Managers can approve reports.", {"roles": {"manager": {}}}, openapi,
                            mode="openai", ai_cfg={"openai": {"model": "gpt-test"}})
    assert out["source"] == "openai:gpt-test"
    assert out["rules"][0]["endpoint"] == "POST /api/reports/{id}/approve"
    assert "<user_stories>" in calls["parse"]["messages"][1]["content"]
