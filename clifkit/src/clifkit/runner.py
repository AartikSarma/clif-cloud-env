"""Run a project's steps in order, write the run manifest, then the release check."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as pkg_version
from pathlib import Path

from .config import ConfigError, Project, read_pyproject
from .context import context_env
from .release import release, write_release_manifest


def _steps(root: Path) -> list[str]:
    steps = read_pyproject(root).get("tool", {}).get("clifkit", {}).get("steps")
    if not steps:
        raise ConfigError("Add the analysis steps to pyproject.toml:\n[tool.clifkit]\nsteps = [\"analysis/01_x.py\", \"analysis/02_y.R\"]")
    for s in steps:
        if Path(s).suffix.lower() not in (".py", ".r"):
            raise ConfigError(f"Step {s!r}: only .py and .R steps are supported")
        if not (root / s).is_file():
            raise ConfigError(f"Step {s!r} not found in {root}")
    return steps


def _uvr() -> str:
    exe = shutil.which("uvr")
    if not exe:
        raise ConfigError("This project has R steps but `uvr` is not installed: https://github.com/nbafrank/uvr")
    return exe


def _git(root: Path, *args: str) -> str | None:
    try:
        return subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def _file_hash(p: Path) -> str | None:
    return hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else None


def _versions(*names: str) -> dict[str, str | None]:
    out = {}
    for n in names:
        try:
            out[n] = pkg_version(n)
        except PackageNotFoundError:
            out[n] = None
    return out


def run_meta(project: Project, steps: list[str]) -> dict:
    root = project.root
    return {
        "project": project.name,
        "site_name": project.site_name,
        "synthetic_data": project.synthetic,
        "clif_version": project.clif_version,
        "data_release": project.data_release,
        "run_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "git_commit": _git(root, "rev-parse", "HEAD"),
        "git_uncommitted_changes": bool(_git(root, "status", "--porcelain")),
        "uv_lock_sha256": _file_hash(root / "uv.lock"),
        "uvr_lock_sha256": _file_hash(root / "uvr.lock"),
        "python": platform.python_version(),
        "platform": sys.platform,
        "packages": _versions("clifkit", "clifpy", "pandas", "polars", "pyarrow", "duckdb"),
        "steps": steps,
    }


def run(project: Project, only: list[str] | None = None) -> int:
    root = project.root
    steps = _steps(root)
    partial = bool(only)
    if only:
        steps = [s for s in steps if any(o in s for o in only)]
        if not steps:
            raise ConfigError(f"No step matches --only {' '.join(only)}")
    print(f"clifkit: project {project.name} | site {project.site_name} | CLIF {project.clif_version}"
          + (" (synthetic)" if project.synthetic else ""))
    print(f"clifkit: data         {project.data_dir}")
    print(f"clifkit: intermediate {project.intermediate_dir}")
    print(f"clifkit: results      {project.results_dir}")
    if not project.synthetic:
        print("clifkit: reminder: the workspace folders must be on an encrypted disk (SOP.md)")

    for d in (project.log_dir, project.intermediate_dir, project.results_dir):
        d.mkdir(parents=True, exist_ok=True)
    shutil.rmtree(project.candidates_dir, ignore_errors=True)
    project.candidates_dir.mkdir(parents=True)

    env = {**os.environ, **context_env(project), "PYTHONUTF8": "1"}
    if any(Path(s).suffix.lower() == ".r" for s in steps):
        print("clifkit: syncing R packages (uvr sync)")
        subprocess.run([_uvr(), "sync"], cwd=root, env=env, check=True)

    for s in steps:
        print(f"clifkit: --> {s}", flush=True)
        cmd = [sys.executable, s] if Path(s).suffix.lower() == ".py" else [_uvr(), "run", s]
        result = subprocess.run(cmd, cwd=root, env=env)
        if result.returncode != 0:
            print(f"clifkit: step {s} failed (exit {result.returncode}); nothing released", file=sys.stderr)
            return result.returncode

    meta = run_meta(project, steps)
    manifest = project.results_dir / "run_manifest.json"
    manifest.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    print(f"clifkit: wrote {manifest}")

    if partial:
        print("clifkit: --only ran part of the project, so the release check was skipped; run all steps to release")
        return 0

    reports = release(project.candidates_dir, project.release_dir, project.site_name, project.min_cell_size)
    write_release_manifest(project.release_dir, meta, reports, project.min_cell_size)
    print(f"clifkit: {len(reports)} file(s) passed the release check (n >= {project.min_cell_size}) "
          f"and were copied to {project.release_dir}")
    review = [r.name for r in reports if r.kind == "needs_human_review"]
    if review:
        print(f"clifkit: figures and text can't be checked automatically: {', '.join(review)}")
    if not project.synthetic:
        print("clifkit: a person must review every released file before it is committed")
    return 0
