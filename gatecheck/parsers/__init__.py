"""Route discovery for each supported framework."""
from __future__ import annotations

import ast
import fnmatch
from pathlib import Path

from ..models import Route
from .express_parser import parse_express
from .fastapi_parser import parse_fastapi
from .flask_parser import parse_flask

__all__ = ["discover_routes", "iter_source_files"]


def _excluded(rel: str, patterns: list[str]) -> bool:
    rel = rel.replace("\\", "/")
    return any(fnmatch.fnmatch(rel, p) or fnmatch.fnmatch("/" + rel, p) for p in patterns)


def iter_source_files(root: Path, cfg: dict) -> list[Path]:
    out: list[Path] = []
    includes = cfg.get("include") or ["."]
    for inc in includes:
        base = (root / inc).resolve()
        if base.is_file():
            candidates = [base]
        elif base.is_dir():
            candidates = [p for ext in ("*.py", "*.js", "*.ts", "*.mjs", "*.cjs") for p in base.rglob(ext)]
        else:
            continue
        for p in candidates:
            try:
                rel = p.relative_to(root).as_posix()
            except ValueError:
                rel = p.as_posix()
            if not _excluded(rel, cfg.get("exclude", [])) and p not in out:
                out.append(p)
    return sorted(out)


def discover_routes(root: Path, cfg: dict) -> tuple[list[Route], list[str]]:
    """Return (routes, warnings) for every supported source file under root."""
    py_files: list[tuple[str, str, ast.Module]] = []
    js_files: list[tuple[str, str]] = []
    warnings: list[str] = []
    for path in iter_source_files(root, cfg):
        try:
            rel = path.relative_to(root).as_posix()
        except ValueError:
            rel = path.as_posix()
        try:
            src = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            warnings.append(f"{rel}: could not read ({exc})")
            continue
        if path.suffix == ".py":
            try:
                py_files.append((rel, src, ast.parse(src)))
            except SyntaxError as exc:
                warnings.append(f"{rel}: syntax error at line {exc.lineno}; skipped")
        else:
            js_files.append((rel, src))

    routes = parse_fastapi(py_files, cfg) + parse_flask(py_files, cfg) + parse_express(js_files, cfg)
    # de-duplicate (same method/path/file/line can be found twice by api_route + method decorators)
    seen, unique = set(), []
    for r in routes:
        k = (r.method, r.path, r.file, r.line)
        if k not in seen:
            seen.add(k)
            unique.append(r)
    unique.sort(key=lambda r: (r.path, r.method))
    return unique, warnings
