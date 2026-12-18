"""One place for every AI call GateCheck makes, so the provider is a setting.

Providers:
* "anthropic": Claude through the official `anthropic` SDK (structured output via `beta.messages.parse`).
* "openai":    GPT through the official `openai` SDK (structured output via `chat.completions.parse`).

Choosing a provider (first match wins):
1. the CLI flag: --ai claude | --ai openai
2. the GATECHECK_AI_PROVIDER environment variable (anthropic | openai)
3. `ai.provider` in .gatecheck.yml / qa.yml
4. with --ai auto, whichever provider has a key; if none, the built-in (no network) mode.

Keys are never read from config files. Config only names the environment variable that holds the key
(`api_key_env`), and a git-ignored `.env` file in the working directory is loaded at start-up.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Optional

PROVIDERS = ("anthropic", "openai")
ALIASES = {"claude": "anthropic", "anthropic": "anthropic", "openai": "openai", "gpt": "openai"}
DEFAULTS = {
    "anthropic": {"model": "claude-opus-5-5", "effort": "medium", "api_key_env": "ANTHROPIC_API_KEY"},
    "openai": {"model": "gpt-6.2-sol", "api_key_env": "OPENAI_API_KEY", "base_url": ""},
}
LABEL = {"anthropic": "claude", "openai": "openai"}


# ----------------------------------------------------------------------------- settings
def load_dotenv(path: Path | str = ".env") -> list[str]:
    """Load KEY=VALUE lines from a .env file without overriding variables already set. Returns names loaded."""
    p = Path(path)
    if not p.is_file():
        return []
    loaded = []
    for raw in p.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.removeprefix("export ").partition("=")
        key, value = key.strip(), value.strip().strip('"').strip("'")
        if key and value and key not in os.environ:   # skip blanks: an empty key would hide an `ant auth login` sign-in
            os.environ[key] = value
            loaded.append(key)
    return loaded


def provider_cfg(ai_cfg: dict[str, Any], provider: str) -> dict[str, Any]:
    """Settings for one provider. Older configs put the Claude model/effort directly under `ai:`."""
    out = dict(DEFAULTS[provider])
    out.update({k: v for k, v in (ai_cfg.get(provider) or {}).items() if v not in (None, "")})
    if provider == "anthropic":   # legacy keys are not in the defaults, so if present the user set them
        for k in ("model", "effort", "api_key_env"):
            if ai_cfg.get(k):
                out[k] = ai_cfg[k]
    return out


def sdk_installed(provider: str) -> bool:
    try:
        __import__("anthropic" if provider == "anthropic" else "openai")
        return True
    except ImportError:
        return False


def key_found(provider: str, ai_cfg: dict[str, Any]) -> bool:
    env = provider_cfg(ai_cfg, provider)["api_key_env"]
    if os.environ.get(env):
        return True
    if provider == "anthropic":   # the SDK also accepts an auth token or an `ant auth login` profile
        return bool(os.environ.get("ANTHROPIC_AUTH_TOKEN") or (Path.home() / ".config" / "anthropic").exists())
    return False


def available(provider: str, ai_cfg: dict[str, Any]) -> bool:
    return sdk_installed(provider) and key_found(provider, ai_cfg)


def preferred(ai_cfg: dict[str, Any]) -> str:
    p = ALIASES.get((os.environ.get("GATECHECK_AI_PROVIDER") or ai_cfg.get("provider") or "anthropic").lower())
    return p or "anthropic"


def choose(mode: str, ai_cfg: dict[str, Any]) -> Optional[str]:
    """Provider to use for a mode (auto | claude | openai | ...), or None for the built-in mode."""
    if mode in ALIASES:
        return ALIASES[mode]
    if mode != "auto":
        return None
    first = preferred(ai_cfg)
    for p in (first, *[x for x in PROVIDERS if x != first]):
        if available(p, ai_cfg):
            return p
    return None


def status(ai_cfg: dict[str, Any]) -> dict[str, Any]:
    """What the dashboard and `gatecheck ai-status` show. Never includes key values."""
    return {
        "preferred": preferred(ai_cfg),
        "auto_choice": choose("auto", ai_cfg),
        "providers": {p: {"model": provider_cfg(ai_cfg, p)["model"], "api_key_env": provider_cfg(ai_cfg, p)["api_key_env"],
                          "sdk_installed": sdk_installed(p), "key_found": key_found(p, ai_cfg)} for p in PROVIDERS},
    }


# ----------------------------------------------------------------------------- calls
def structured(provider: str, system: str, user: str, model_cls: type, ai_cfg: dict[str, Any],
               max_tokens: int = 16000) -> Optional[tuple[dict[str, Any], str]]:
    """Ask the provider for an answer matching the Pydantic class `model_cls`.

    Returns (answer as dict, "claude:<model>" or "openai:<model>"), or None when the call fails or is refused,
    so callers can fall back to built-in behaviour.
    """
    if not sdk_installed(provider):
        return None
    cfg = provider_cfg(ai_cfg, provider)
    if provider == "anthropic":
        return _anthropic(system, user, model_cls, cfg, max_tokens)
    return _openai(system, user, model_cls, cfg, max_tokens)


def _anthropic(system, user, model_cls, cfg, max_tokens):
    import anthropic

    key = os.environ.get(cfg["api_key_env"])
    client = anthropic.Anthropic(api_key=key) if key else anthropic.Anthropic()
    try:
        response = client.beta.messages.parse(
            model=cfg["model"],
            max_tokens=max_tokens,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            output_config={"effort": cfg.get("effort", "medium")},
            system=system,
            messages=[{"role": "user", "content": user}],
            output_format=model_cls,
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
    return response.parsed_output.model_dump(), f"claude:{response.model}"


def _openai(system, user, model_cls, cfg, max_tokens):
    import openai

    kwargs: dict[str, Any] = {}
    key = os.environ.get(cfg["api_key_env"])
    if key:
        kwargs["api_key"] = key
    if cfg.get("base_url"):
        kwargs["base_url"] = cfg["base_url"]
    try:
        client = openai.OpenAI(**kwargs)
        completion = client.chat.completions.parse(
            model=cfg["model"],
            messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
            response_format=model_cls,
            max_completion_tokens=max_tokens,
        )
    except openai.AuthenticationError:
        return None
    except openai.RateLimitError:
        return None
    except openai.APIStatusError:
        return None
    except openai.APIConnectionError:
        return None
    except openai.OpenAIError:          # missing key, LengthFinishReasonError, ContentFilterFinishReasonError
        return None
    message = completion.choices[0].message
    if message.refusal or message.parsed is None:
        return None
    return message.parsed.model_dump(), f"openai:{completion.model}"
