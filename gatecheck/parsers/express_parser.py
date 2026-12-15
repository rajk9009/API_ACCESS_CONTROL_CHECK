"""Express.js route discovery.

A lightweight tokenizer (not a full JS parser) that understands:
    router.get('/orders/:id', authenticate, requireRole('admin'), handler)
    router.use(authenticate)                      // applies to later routes
    app.use('/admin', requireAdmin)               // applies to later routes under /admin
Good enough for the common 90%; OpenAPI import covers the rest.
"""
from __future__ import annotations

import re
from typing import Optional

from ..models import Route
from .common import SUPPRESS_RE, normalise_path, path_params

CALL_RE = re.compile(r"\b([A-Za-z_$][\w$]*)\.(get|post|put|patch|delete|all|use)\s*\(")
OWNER_CMP_RE = re.compile(
    r"(req\.user\.(?:id|_id|userId|sub)\s*[!=]==?)|([!=]==?\s*req\.user\.(?:id|_id|userId|sub))"
    r"|((?:ownerId|userId|owner|tenantId|orgId)\s*:\s*req\.user\.(?:id|_id|userId|sub|orgId|tenantId))"
)
INLINE_ROLE_RE = re.compile(r"req\.user\.(?:role|roles|isAdmin|is_admin|permissions)\b")


def _matching_paren(text: str, open_idx: int) -> int:
    depth, i, quote = 0, open_idx, None
    while i < len(text):
        ch = text[i]
        if quote:
            if ch == "\\":
                i += 2
                continue
            if ch == quote:
                quote = None
        elif ch in "'\"`":
            quote = ch
        elif text.startswith("//", i):
            nl = text.find("\n", i)
            i = len(text) if nl == -1 else nl
            continue
        elif ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return len(text) - 1


def _split_args(arg_text: str) -> list[str]:
    args, depth, quote, cur = [], 0, None, []
    i = 0
    while i < len(arg_text):
        ch = arg_text[i]
        if quote:
            cur.append(ch)
            if ch == "\\" and i + 1 < len(arg_text):
                cur.append(arg_text[i + 1])
                i += 2
                continue
            if ch == quote:
                quote = None
        elif ch in "'\"`":
            quote = ch
            cur.append(ch)
        elif ch in "([{":
            depth += 1
            cur.append(ch)
        elif ch in ")]}":
            depth -= 1
            cur.append(ch)
        elif ch == "," and depth == 0:
            args.append("".join(cur).strip())
            cur = []
        else:
            cur.append(ch)
        i += 1
    if "".join(cur).strip():
        args.append("".join(cur).strip())
    return args


def _string_literal(arg: str) -> Optional[str]:
    m = re.fullmatch(r"""(['"`])(.*)\1""", arg.strip(), re.S)
    return m.group(2) if m else None


def _middleware_name(arg: str) -> str:
    arg = arg.strip()
    m = re.match(r"([A-Za-z_$][\w$.]*)", arg)
    return m.group(1) if m else ""


def _classify(names: list[str], auth_set: set[str], role_set: set[str]) -> tuple[list[str], list[str]]:
    auth, roles = [], []
    for n in names:
        short = n.split(".")[-1]
        if n in role_set or short in role_set:
            roles.append(n)
        elif n in auth_set or short in auth_set:
            auth.append(n)
    return auth, roles


def parse_express(files: list[tuple[str, str]], cfg: dict) -> list[Route]:
    auth_set = set(cfg["auth"]["express_middleware"])
    role_set = set(cfg["roles"]["express_middleware"])
    owner_funcs = cfg["ownership"]["functions"]
    routes: list[Route] = []

    for rel, src in files:
        lines = src.splitlines()
        # object -> list of (prefix, auth, roles) collected from .use() calls seen so far
        uses: dict[str, list[tuple[str, list[str], list[str]]]] = {}
        for m in CALL_RE.finditer(src):
            obj, verb = m.group(1), m.group(2)
            open_idx = m.end() - 1
            close_idx = _matching_paren(src, open_idx)
            args = _split_args(src[open_idx + 1:close_idx])
            if not args:
                continue
            line = src.count("\n", 0, m.start()) + 1
            first = _string_literal(args[0])

            if verb == "use":
                prefix = first or ""
                mws = [_middleware_name(a) for a in (args[1:] if first is not None else args)]
                auth, roles = _classify(mws, auth_set, role_set)
                if auth or roles:
                    uses.setdefault(obj, []).append((normalise_path(prefix) if prefix else "", auth, roles))
                continue
            if first is None or not first.startswith("/"):
                continue  # e.g. req.get('Authorization') or map.get(key)

            path = normalise_path(first)
            middle = args[1:-1]
            handler_text = args[-1] if len(args) > 1 else ""
            auth, roles = _classify([_middleware_name(a) for a in middle], auth_set, role_set)
            for prefix, u_auth, u_roles in uses.get(obj, []):
                if not prefix or path == prefix or path.startswith(prefix.rstrip("/") + "/"):
                    auth += u_auth
                    roles += u_roles
            if INLINE_ROLE_RE.search(handler_text):
                roles.append("inline:req.user.role")
            evidence = None
            om = OWNER_CMP_RE.search(handler_text)
            if om:
                evidence = f"compares against {om.group(0).strip()}"
            else:
                for fn in owner_funcs:
                    if re.search(rf"\b{re.escape(fn)}\s*\(", handler_text):
                        evidence = f"calls {fn}()"
                        break
            end_line = src.count("\n", 0, close_idx) + 1
            handler_name = _middleware_name(handler_text) if re.fullmatch(r"[\w$.]+", handler_text.strip()) else "<inline>"
            suppressions: dict[str, str] = {}
            for idx in range(max(line - 1, 1), line + 1):
                sm = SUPPRESS_RE.search(lines[idx - 1])
                if sm:
                    for rid in [i.strip().upper() for i in (sm.group(1) or "*").split(",") if i.strip()]:
                        suppressions[rid] = sm.group(2).strip() or "No reason given"
            methods = ["GET", "POST", "PUT", "PATCH", "DELETE"] if verb == "all" else [verb.upper()]
            for method in methods:
                routes.append(Route(
                    framework="express", method=method, path=path, handler=handler_name, file=rel,
                    line=line, end_line=end_line, auth=sorted(set(auth)), roles=sorted(set(roles)),
                    ownership=evidence is not None, ownership_evidence=evidence, user_vars=["req.user"],
                    path_params=path_params(path), source="\n".join(lines[line - 1:end_line]),
                    suppressions=suppressions,
                ))
    return routes
