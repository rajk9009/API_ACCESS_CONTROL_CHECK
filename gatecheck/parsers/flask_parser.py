"""Flask route discovery (app.route / blueprint.route / app.get ...)."""
from __future__ import annotations

import ast

from ..models import Route
from .common import (
    HTTP_METHODS, analyse_body, dotted_name, join_paths, kwarg, last_name,
    parse_suppressions, path_params, str_value,
)


def _is_flask_file(tree: ast.Module) -> bool:
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module and node.module.split(".")[0] == "flask":
            return True
        if isinstance(node, ast.Import) and any(a.name.split(".")[0] == "flask" for a in node.names):
            return True
    return False


def parse_flask(files: list[tuple[str, str, ast.Module]], cfg: dict) -> list[Route]:
    auth_decorators = set(cfg["auth"]["python_decorators"])
    role_decorators = set(cfg["roles"]["python_decorators"])
    user_ids = list(cfg["ownership"]["user_identifiers"])
    routes: list[Route] = []

    for rel, src, tree in files:
        if not _is_flask_file(tree):
            continue
        lines = src.splitlines()
        prefixes: dict[str, str] = {}
        for node in ast.walk(tree):
            # bp = Blueprint("admin", __name__, url_prefix="/admin")
            if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call) and last_name(node.value.func) == "Blueprint":
                for tgt in node.targets:
                    if isinstance(tgt, ast.Name):
                        prefixes[tgt.id] = str_value(kwarg(node.value, "url_prefix")) or ""
            # app.register_blueprint(bp, url_prefix="/api")
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "register_blueprint" and node.args:
                bp = dotted_name(node.args[0])
                extra = str_value(kwarg(node, "url_prefix"))
                if bp and extra:
                    prefixes[bp] = join_paths(extra, prefixes.get(bp, ""))

        for func in ast.walk(tree):
            if not isinstance(func, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            route_decs = []
            auth, roles = [], []
            for dec in func.decorator_list:
                name = last_name(dec)
                if isinstance(dec, ast.Call) and isinstance(dec.func, ast.Attribute) and dec.func.attr in HTTP_METHODS | {"route"}:
                    route_decs.append(dec)
                elif name in role_decorators:
                    roles.append(name)
                elif name in auth_decorators:
                    auth.append(name)
            if not route_decs:
                continue

            ownership, evidence, inline_roles = analyse_body(func, user_ids, cfg)
            start = min([d.lineno for d in func.decorator_list] + [func.lineno])
            end = func.end_lineno or func.lineno
            source = "\n".join(lines[start - 1:end])
            for dec in route_decs:
                raw = str_value(dec.args[0]) if dec.args else str_value(kwarg(dec, "rule"))
                if raw is None:
                    continue
                owner = dotted_name(dec.func.value) or ""
                full = join_paths(prefixes.get(owner, ""), raw)
                if dec.func.attr == "route":
                    mnode = kwarg(dec, "methods")
                    methods = [str_value(e) for e in getattr(mnode, "elts", [])] or ["GET"]
                else:
                    methods = [dec.func.attr]
                for m in methods:
                    routes.append(Route(
                        framework="flask", method=(m or "GET").upper(), path=full, handler=func.name,
                        file=rel, line=start, end_line=end, auth=sorted(set(auth)),
                        roles=sorted(set(roles)) + inline_roles, ownership=ownership,
                        ownership_evidence=evidence, user_vars=user_ids, path_params=path_params(full),
                        source=source, suppressions=parse_suppressions(lines, start, func.lineno),
                    ))
    return routes
