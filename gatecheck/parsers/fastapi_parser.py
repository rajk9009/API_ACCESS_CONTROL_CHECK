"""FastAPI route discovery.

Two passes over every FastAPI file:
1. collect APIRouter()/FastAPI() objects, their prefixes and router-level
   dependencies, plus every include_router() call (with its prefix/dependencies);
2. walk decorated handlers and resolve the full path and the complete set of
   dependencies that protect each one.
"""
from __future__ import annotations

import ast
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from ..models import Route
from .common import (
    HTTP_METHODS, analyse_body, depends_targets, dotted_name, join_paths, kwarg,
    last_name, parse_suppressions, path_params, str_value,
)


@dataclass
class _Router:
    module: str
    var: str
    prefix: str = ""
    deps: list[str] = field(default_factory=list)
    is_app: bool = False


@dataclass
class _Include:
    parent: tuple[str, str]
    target: tuple[str, str]
    prefix: str = ""
    deps: list[str] = field(default_factory=list)


def _module_name(rel: str) -> str:
    return Path(rel).stem


def _import_map(tree: ast.Module) -> dict[str, tuple[str, str]]:
    """local name -> (module stem, attribute or '' for module imports)."""
    out: dict[str, tuple[str, str]] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            mod_stem = (node.module or "").split(".")[-1]
            for alias in node.names:
                local = alias.asname or alias.name
                # `from app.routers import orders` -> orders is (probably) a module
                out[local] = (mod_stem, alias.name)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                local = alias.asname or alias.name.split(".")[-1]
                out[local] = (alias.name.split(".")[-1], "")
    return out


def _resolve_target(expr: ast.AST, module: str, imports: dict[str, tuple[str, str]]) -> Optional[tuple[str, str]]:
    if isinstance(expr, ast.Attribute) and isinstance(expr.value, ast.Name):
        # orders.router -> module "orders", var "router"
        alias = expr.value.id
        mod = imports.get(alias, (alias, ""))
        target_module = mod[1] if mod[1] else mod[0]
        return (target_module, expr.attr)
    if isinstance(expr, ast.Name):
        if expr.id in imports:
            mod, attr = imports[expr.id]
            return (mod, attr or expr.id)
        return (module, expr.id)
    return None


def _is_fastapi_file(tree: ast.Module) -> bool:
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module and node.module.split(".")[0] == "fastapi":
            return True
        if isinstance(node, ast.Import) and any(a.name.split(".")[0] == "fastapi" for a in node.names):
            return True
    return False


def parse_fastapi(files: list[tuple[str, str, ast.Module]], cfg: dict) -> list[Route]:
    files = [f for f in files if _is_fastapi_file(f[2])]
    routers: dict[tuple[str, str], _Router] = {}
    includes: list[_Include] = []

    # ---- pass 1: routers and include_router calls
    for rel, _src, tree in files:
        module = _module_name(rel)
        imports = _import_map(tree)
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call):
                ctor = last_name(node.value.func)
                if ctor in {"APIRouter", "FastAPI"}:
                    for tgt in node.targets:
                        if isinstance(tgt, ast.Name):
                            routers[(module, tgt.id)] = _Router(
                                module=module, var=tgt.id,
                                prefix=str_value(kwarg(node.value, "prefix")) or "",
                                deps=depends_targets(kwarg(node.value, "dependencies")),
                                is_app=ctor == "FastAPI",
                            )
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "include_router":
                parent = dotted_name(node.func.value) or ""
                if not node.args:
                    continue
                target = _resolve_target(node.args[0], module, imports)
                if target:
                    includes.append(_Include(
                        parent=(module, parent), target=target,
                        prefix=str_value(kwarg(node, "prefix")) or "",
                        deps=depends_targets(kwarg(node, "dependencies")),
                    ))

    def mount(key: tuple[str, str], seen: frozenset = frozenset()) -> tuple[str, list[str]]:
        """Prefix and dependencies added by whoever includes router *key*."""
        if key in seen:
            return "", []
        for inc in includes:
            if inc.target == key:
                parent_prefix, parent_deps = mount(inc.parent, seen | {key})
                parent = routers.get(inc.parent)
                p_prefix = parent.prefix if parent else ""
                p_deps = parent.deps if parent else []
                return join_paths(parent_prefix, p_prefix, inc.prefix), parent_deps + p_deps + inc.deps
        return "", []

    auth_names = set(cfg["auth"]["python_dependencies"])
    role_names = set(cfg["roles"]["python_dependencies"])
    routes: list[Route] = []

    # ---- pass 2: handlers
    for rel, src, tree in files:
        module = _module_name(rel)
        lines = src.splitlines()
        for func in ast.walk(tree):
            if not isinstance(func, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for dec in func.decorator_list:
                if not (isinstance(dec, ast.Call) and isinstance(dec.func, ast.Attribute)):
                    continue
                attr = dec.func.attr
                if attr not in HTTP_METHODS and attr != "api_route":
                    continue
                router_var = dotted_name(dec.func.value) or ""
                router = routers.get((module, router_var))
                if router is None and router_var not in {"app", "router", "api"}:
                    continue
                raw_path = str_value(dec.args[0]) if dec.args else str_value(kwarg(dec, "path"))
                if raw_path is None:
                    continue
                if attr == "api_route":
                    methods_node = kwarg(dec, "methods")
                    methods = [str_value(e) for e in getattr(methods_node, "elts", [])] or ["GET"]
                else:
                    methods = [attr]

                mount_prefix, mount_deps = mount((module, router_var))
                prefix = router.prefix if router else ""
                full_path = join_paths(mount_prefix, prefix, raw_path)

                deps = list(mount_deps) + (router.deps if router else []) + depends_targets(kwarg(dec, "dependencies"))
                user_vars: list[str] = []
                args = func.args
                positional = args.posonlyargs + args.args
                defaults = [None] * (len(positional) - len(args.defaults)) + list(args.defaults)
                pairs = list(zip(positional, defaults)) + list(zip(args.kwonlyargs, args.kw_defaults))
                for arg, default in pairs:
                    found = depends_targets(default) + depends_targets(arg.annotation)
                    for name in found:
                        deps.append(name)
                        if name in auth_names or name in role_names:
                            user_vars.append(arg.arg)

                auth = sorted({d for d in deps if d in auth_names})
                roles = sorted({d for d in deps if d in role_names})
                ownership, evidence, inline_roles = analyse_body(func, user_vars, cfg)
                roles = roles + inline_roles

                start = min([d.lineno for d in func.decorator_list] + [func.lineno])
                end = func.end_lineno or func.lineno
                source = "\n".join(lines[start - 1:end])
                for method in methods:
                    routes.append(Route(
                        framework="fastapi", method=(method or "GET").upper(), path=full_path,
                        handler=func.name, file=rel, line=start, end_line=end,
                        auth=auth, roles=roles, ownership=ownership, ownership_evidence=evidence,
                        user_vars=user_vars, path_params=path_params(full_path), source=source,
                        suppressions=parse_suppressions(lines, start, func.lineno),
                    ))
    return routes
