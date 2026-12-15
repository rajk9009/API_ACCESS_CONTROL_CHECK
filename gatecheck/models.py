"""Core data structures shared by parsers, rules, verifier and reporters."""
from __future__ import annotations

import hashlib
from dataclasses import asdict, dataclass, field
from typing import Any, Optional

SEVERITY_ORDER = {"critical": 4, "high": 3, "medium": 2, "low": 1, "info": 0}


@dataclass
class Route:
    """One HTTP endpoint discovered in source code."""

    framework: str            # fastapi | flask | express
    method: str               # GET, POST, ...
    path: str                 # full path template, e.g. /api/orders/{order_id}
    handler: str              # function name (or "<inline>" for express)
    file: str                 # path relative to the scan root
    line: int
    end_line: int
    auth: list[str] = field(default_factory=list)       # auth mechanisms found
    roles: list[str] = field(default_factory=list)      # role / permission checks found
    ownership: bool = False                              # object-level check found
    ownership_evidence: Optional[str] = None
    user_vars: list[str] = field(default_factory=list)   # names bound to the current user
    path_params: list[str] = field(default_factory=list)
    source: str = ""
    suppressions: dict[str, str] = field(default_factory=dict)  # rule id or "*" -> reason

    @property
    def authenticated(self) -> bool:
        return bool(self.auth or self.roles)

    @property
    def key(self) -> str:
        return f"{self.method} {self.path}"

    @property
    def id_params(self) -> list[str]:
        out = []
        for p in self.path_params:
            low = p.lower()
            if low in {"id", "uuid", "pk", "slug"} or low.endswith("id") or low.endswith("_uuid"):
                out.append(p)
        return out

    @property
    def protection_level(self) -> int:
        """0 = public, 1 = signed-in, 2 = signed-in + ownership, 3 = role/permission."""
        if self.roles:
            return 3
        if self.ownership:
            return 2
        if self.auth:
            return 1
        return 0

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["key"] = self.key
        d["authenticated"] = self.authenticated
        d["protection_level"] = self.protection_level
        d["id_params"] = self.id_params
        return d


@dataclass
class Finding:
    rule_id: str
    title: str
    severity: str
    message: str
    recommendation: str
    route: Route
    cwe: str = ""
    owasp: str = ""
    status: str = "open"                 # open | suppressed
    suppression_reason: Optional[str] = None
    is_new: bool = True
    ai: Optional[dict[str, Any]] = None
    verification: Optional[dict[str, Any]] = None

    @property
    def id(self) -> str:
        raw = f"{self.rule_id}|{self.route.method}|{self.route.path}|{self.route.file}"
        return hashlib.sha1(raw.encode()).hexdigest()[:12]

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "rule_id": self.rule_id,
            "title": self.title,
            "severity": self.severity,
            "message": self.message,
            "recommendation": self.recommendation,
            "cwe": self.cwe,
            "owasp": self.owasp,
            "status": self.status,
            "suppression_reason": self.suppression_reason,
            "is_new": self.is_new,
            "ai": self.ai,
            "verification": self.verification,
            "route": self.route.to_dict(),
        }


def route_from_dict(d: dict[str, Any]) -> Route:
    fields = Route.__dataclass_fields__.keys()
    return Route(**{k: v for k, v in d.items() if k in fields})
