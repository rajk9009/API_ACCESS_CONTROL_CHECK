"""Loads a QA project folder (qa.yml + requirements + roles + OpenAPI) and keeps its state files."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import yaml


class QAProject:
    def __init__(self, folder: str | Path):
        self.dir = Path(folder).resolve()
        cfg_path = self.dir / "qa.yml"
        if not cfg_path.exists():
            raise FileNotFoundError(f"No qa.yml in {self.dir}")
        self.cfg: dict[str, Any] = yaml.safe_load(cfg_path.read_text()) or {}
        self.runs_dir = self.dir / "runs"

    # ---------------------------------------------------------------- inputs
    def requirements_text(self) -> str:
        return (self.dir / self.cfg.get("requirements", "requirements.md")).read_text()

    def roles(self) -> dict[str, Any]:
        p = self.dir / self.cfg.get("roles", "roles.yml")
        return yaml.safe_load(p.read_text()) if p.exists() else {}

    def openapi(self) -> dict[str, Any]:
        p = self.dir / self.cfg.get("openapi", "openapi.json")
        return json.loads(p.read_text()) if p.exists() else {"paths": {}}

    # ---------------------------------------------------------------- state
    def _read(self, name: str, default: Any) -> Any:
        p = self.dir / name
        return json.loads(p.read_text()) if p.exists() else default

    def _write(self, name: str, data: Any) -> None:
        p = self.dir / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(data, indent=2) + "\n")

    def plan(self) -> dict[str, Any]:
        return self._read("plan.json", {})

    def save_plan(self, plan: dict[str, Any]) -> None:
        self._write("plan.json", plan)

    def review(self) -> dict[str, Any]:
        r = self._read("review.json", {})
        r.setdefault("cases", {})
        r.setdefault("answers", {})
        return r

    def save_review(self, review: dict[str, Any]) -> None:
        self._write("review.json", review)

    def run_names(self) -> list[str]:
        if not self.runs_dir.exists():
            return []
        runs = [json.loads(p.read_text()) for p in self.runs_dir.glob("*.json")]
        return [r["label"] for r in sorted(runs, key=lambda r: r.get("started_at", ""))]

    def load_run(self, label: str) -> dict[str, Any]:
        p = self.runs_dir / f"{_safe(label)}.json"
        if not p.exists():
            raise FileNotFoundError(f"No run named '{label}'")
        return json.loads(p.read_text())

    def save_run(self, run: dict[str, Any]) -> Path:
        self.runs_dir.mkdir(parents=True, exist_ok=True)
        p = self.runs_dir / f"{_safe(run['label'])}.json"
        p.write_text(json.dumps(run, indent=2) + "\n")
        return p


def _safe(label: str) -> str:
    return "".join(c if c.isalnum() or c in "-_." else "_" for c in label)[:60] or "run"
