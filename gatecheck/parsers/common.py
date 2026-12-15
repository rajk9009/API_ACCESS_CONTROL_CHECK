"""Helpers shared by the Python (FastAPI / Flask) parsers."""
from __future__ import annotations

import ast
import re
from typing import Iterable, Optional

PATH_PARAM_RE = re.compile(r"\{([A-Za-z_][\w]*)(?::[^}]*)?\}|<(?:[\w]+:)?([A-Za-z_]\w*)>|:([A-Za-z_]\w*)")
SUPPRESS_RE = re.compile(r"gatecheck:\s*ignore(?:\[([A-Za-z0-9_, ]+)\])?\s*[-:]?\s*(.*)", re.IGNORECASE)
HTTP_METHODS = {"get", "post", "put", "patch", "delete", "head", "options"}


def path_params(path: str) -> list[str]:
    """Extract parameter names from FastAPI ({id}), Flask (<int:id>) or Express (:id) paths."""
    out = []
    for m in PATH_PARAM_RE.finditer(path):
        name = m.group(1) or m.group(2) or m.group(3)
        if name and name not in out:
            out.append(name)
    return out


def normalise_path(path: str) -> str:
    """Render Flask <int:id> and Express :id params as {id} so all frameworks look alike."""
    path = re.sub(r"<(?:[\w]+:)?([A-Za-z_]\w*)>", r"{\1}", path)
    path = re.sub(r"(?<=/):([A-Za-z_]\w*)", r"{\1}", path)
    path = re.sub(r"/{2,}", "/", path)
    if len(path) > 1:
        path = path.rstrip("/")
    return path or "/"


def join_paths(*parts: str) -> str:
    joined = "/".join(p.strip("/") for p in parts if p and p.strip("/"))
    return normalise_path("/" + joined)


def dotted_name(node: ast.AST) -> Optional[str]:
    """Return 'a.b.c' for Name/Attribute chains, the callee for Calls, else None."""
    if isinstance(node, ast.Call):
        return dotted_name(node.func)
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        base = dotted_name(node.value)
        return f"{base}.{node.attr}" if base else node.attr
    return None


def last_name(node: ast.AST) -> Optional[str]:
    name = dotted_name(node)
    return name.split(".")[-1] if name else None


def str_value(node: Optional[ast.AST]) -> Optional[str]:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None


def kwarg(call: ast.Call, name: str) -> Optional[ast.AST]:
    for kw in call.keywords:
        if kw.arg == name:
            return kw.value
    return None


def depends_targets(node: Optional[ast.AST]) -> list[str]:
    """Names inside Depends(x)/Security(x) found anywhere under *node*."""
    out: list[str] = []
    if node is None:
        return out
    for sub in ast.walk(node):
        if isinstance(sub, ast.Call) and last_name(sub.func) in {"Depends", "Security"} and sub.args:
            name = last_name(sub.args[0])
            if name:
                out.append(name)
    return out


def parse_suppressions(lines: list[str], start: int, end: int) -> dict[str, str]:
    """Read `# gatecheck: ignore[GC001] reason` comments between 1-based lines start..end."""
    out: dict[str, str] = {}
    for idx in range(max(start - 1, 1), min(end, len(lines)) + 1):
        m = SUPPRESS_RE.search(lines[idx - 1])
        if not m:
            continue
        reason = m.group(2).strip() or "No reason given"
        ids = [i.strip().upper() for i in (m.group(1) or "*").split(",") if i.strip()]
        for rid in ids:
            out[rid] = reason
    return out


def references_user(node: ast.AST, user_vars: Iterable[str]) -> Optional[str]:
    """Return the source-ish text if *node* refers to a user variable (user, user.id, user['id'])."""
    user_vars = set(user_vars)
    for sub in ast.walk(node):
        name = dotted_name(sub) if isinstance(sub, (ast.Name, ast.Attribute, ast.Call)) else None
        if not name:
            continue
        root = name.split(".")[0]
        if root in user_vars or name in user_vars or any(name.startswith(u + ".") for u in user_vars if "." in u):
            return name
    return None


def analyse_body(func: ast.AST, user_vars: list[str], cfg: dict) -> tuple[bool, Optional[str], list[str]]:
    """Look inside a handler for ownership and inline role checks.

    Returns (ownership_found, evidence, inline_roles).
    """
    own_cfg = cfg["ownership"]
    role_attrs = set(cfg["roles"]["user_attributes"])
    owner_funcs = set(own_cfg["functions"])
    scoping = set(own_cfg["scoping_keywords"])
    inline_roles: list[str] = []
    evidence: Optional[str] = None

    for node in ast.walk(func):
        # role checks: `if user.role != "admin"`, `if not user.is_admin`
        if isinstance(node, (ast.Compare, ast.If, ast.UnaryOp, ast.BoolOp)):
            for sub in ast.walk(node):
                if isinstance(sub, ast.Attribute) and sub.attr in role_attrs and references_user(sub.value, user_vars):
                    tag = f"inline:{dotted_name(sub)}"
                    if tag not in inline_roles:
                        inline_roles.append(tag)
        if evidence:
            continue
        # helper call: assert_owner(order, user)
        if isinstance(node, ast.Call) and last_name(node.func) in owner_funcs:
            evidence = f"calls {last_name(node.func)}()"
            continue
        # scoped query: repo.get(order_id, owner_id=user.id)
        if isinstance(node, ast.Call):
            for kw in node.keywords:
                if kw.arg in scoping and references_user(kw.value, user_vars):
                    evidence = f"query scoped with {kw.arg}={references_user(kw.value, user_vars)}"
                    break
            if evidence:
                continue
        # comparison: if order.owner_id != user.id
        if isinstance(node, ast.Compare):
            parts = [node.left, *node.comparators]
            hits = [references_user(p, user_vars) for p in parts]
            if any(hits) and not all(hits):
                ref = next(h for h in hits if h)
                if ref.split(".")[-1] not in role_attrs:
                    evidence = f"compares against {ref}"
    return evidence is not None, evidence, inline_roles
