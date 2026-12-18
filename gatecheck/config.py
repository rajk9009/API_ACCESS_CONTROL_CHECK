"""Loads .gatecheck.yml and merges it over safe defaults.

Every organisation names its auth helpers differently, so the conventions
GateCheck looks for are configuration, not code.
"""
from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import yaml

DEFAULTS: dict[str, Any] = {
    "project": "My API",
    "include": ["."],
    "exclude": [
        "**/node_modules/**", "**/.venv/**", "**/venv/**", "**/.git/**",
        "**/tests/**", "**/test/**", "**/__pycache__/**", "**/dist/**", "**/build/**",
    ],
    "auth": {
        # FastAPI: Depends(<name>) / Security(<name>)
        "python_dependencies": ["get_current_user", "get_current_active_user", "require_user", "current_user"],
        # Flask / Django style decorators
        "python_decorators": ["login_required", "jwt_required", "auth_required", "token_required"],
        # Express middleware identifiers
        "express_middleware": ["authenticate", "requireAuth", "isAuthenticated", "verifyToken", "passport.authenticate", "auth"],
    },
    "roles": {
        "python_dependencies": ["require_admin", "require_role", "require_roles", "require_permission", "admin_required"],
        "python_decorators": ["admin_required", "roles_required", "role_required", "permission_required", "superuser_required"],
        "express_middleware": ["requireRole", "requireAdmin", "isAdmin", "authorize", "checkPermission"],
        # attributes on the user object that indicate an inline role check
        "user_attributes": ["role", "roles", "is_admin", "is_superuser", "is_staff", "permissions"],
    },
    "ownership": {
        # helper functions that enforce object-level access
        "functions": ["assert_owner", "check_ownership", "ensure_owner", "authorize_resource", "verify_owner"],
        # keyword arguments that scope a query to the caller, e.g. get(order_id, owner_id=user.id)
        "scoping_keywords": ["owner_id", "user_id", "tenant_id", "org_id", "organization_id", "account_id", "customer_id"],
        # names that refer to the signed-in user in Flask / Express code
        "user_identifiers": ["current_user", "g.user", "get_jwt_identity", "req.user"],
    },
    "public_routes": ["GET /health", "GET /healthz", "GET /ready", "GET /status", "GET /docs", "GET /openapi.json", "POST /*/login", "POST /login"],
    "privileged_path_patterns": ["/admin", "/internal", "/manage", "/management", "/superuser", "/staff"],
    "debug_path_patterns": ["/debug", "/actuator", "/_debug", "/__debug", "/env", "/phpinfo", "/console", "/trace"],
    "sensitive_path_patterns": ["user", "account", "order", "invoice", "payment", "card", "profile", "patient", "salary", "report", "admin", "refund", "document"],
    "gateway_protected_prefixes": [],
    "ai": {
        # Which AI writes explanations and fixes when --ai auto: "anthropic" (Claude) or "openai" (GPT).
        # Keys are read from the environment variable named in api_key_env (or a git-ignored .env file).
        "provider": "anthropic",
        "anthropic": {"model": "claude-opus-5-5", "effort": "medium", "api_key_env": "ANTHROPIC_API_KEY"},
        "openai": {"model": "gpt-6.2-sol", "api_key_env": "OPENAI_API_KEY", "base_url": ""},
        "cache_file": ".gatecheck/ai-cache.json",
    },
    "verify": {
        "base_url": "http://127.0.0.1:8011",
        "allowed_hosts": ["127.0.0.1", "localhost"],
        "allow_methods": ["GET"],
        "delay_ms": 50,
        "timeout_s": 5,
        "login": {"path": "/api/auth/login", "token_field": "access_token", "header": "Authorization", "scheme": "Bearer"},
        "identities": {},
        "attacker": "user_a",
        "victim": "user_b",
        "admin": "admin",
        "fixtures": {},
        "write_fixtures": {},
        "bodies": {},
    },
}


def _merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(base)
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def load_config(path: str | Path | None) -> dict[str, Any]:
    """Return defaults merged with the YAML file at *path* (if it exists)."""
    data: dict[str, Any] = {}
    if path:
        p = Path(path)
        if p.exists():
            data = yaml.safe_load(p.read_text()) or {}
    cfg = _merge(DEFAULTS, data)
    # Allow `extend_*` keys to append to defaults instead of replacing them.
    for section in ("auth", "roles", "ownership"):
        for key, values in (data.get(section, {}) or {}).items():
            if key.startswith("extend_") and isinstance(values, list):
                target = key[len("extend_"):]
                cfg[section][target] = list(dict.fromkeys(cfg[section].get(target, []) + values))
    for key in ("public_routes", "privileged_path_patterns", "debug_path_patterns", "sensitive_path_patterns"):
        extra = data.get(f"extend_{key}")
        if isinstance(extra, list):
            cfg[key] = list(dict.fromkeys(cfg[key] + extra))
    return cfg
