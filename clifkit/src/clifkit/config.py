"""Read the project's config/config.json and resolve the data zones from the local project SOP.

| Zone            | Setting                  | Default                                      |
|-----------------|--------------------------|----------------------------------------------|
| 1. Core tables  | data_directory           | (required; read in place, never copied)      |
| 2. Intermediate | intermediate_directory   | <repo parent>/clif_workspace/<repo>/intermediate |
| 3. Results      | results_directory        | <repo parent>/clif_workspace/<repo>/results  |
| 4. Release      | output/final_no_phi/     | in the repo; committed after human review    |
| Logs            | output_directory         | <repo parent>/clif_workspace/<repo>/logs     |

Workspace folders must sit outside the repo and outside data_directory, on an encrypted disk.
"""

from __future__ import annotations

import json
import os
import tomllib
from dataclasses import dataclass
from pathlib import Path

CLIF_VERSIONS = ("2.1", "3.0")
CONFIG_PATH = Path("config") / "config.json"
RELEASE_DIR = Path("output") / "final_no_phi"
CANDIDATES_DIRNAME = "_release_candidates"
DEFAULT_MIN_CELL_SIZE = 10  # the consortium template's rule: n >= 10

# Environment variables pointing at the synthetic datasets (set in the CLIF cloud environment).
SYNTHETIC_ENV = {"3.0": "CLIF_SYNTH_DATA_V3_0", "2.1": "CLIF_SYNTH_DATA_V2_1"}
SYNTHETIC_TIMEZONE = "US/Central"

# Workspace setting -> default subfolder of clif_workspace/<repo>/
WORKSPACE_KEYS = {
    "output_directory": "logs",
    "intermediate_directory": "intermediate",
    "results_directory": "results",
}


class ConfigError(Exception):
    """A project setting is missing or breaks the data-zone rules."""


def find_project_root(start: Path | None = None) -> Path:
    here = (start or Path.cwd()).resolve()
    for d in (here, *here.parents):
        if (d / "pyproject.toml").is_file():
            return d
    raise ConfigError(f"No pyproject.toml found in {here} or its parents")


def read_pyproject(root: Path) -> dict:
    with (root / "pyproject.toml").open("rb") as f:
        return tomllib.load(f)


def _expand(value: str) -> Path:
    return Path(os.path.expandvars(os.path.expanduser(value)))


def _is_within(child: Path, parent: Path) -> bool:
    child, parent = child.resolve(), parent.resolve()
    return child == parent or parent in child.parents


@dataclass(frozen=True)
class Project:
    name: str  # [project] name in pyproject.toml
    root: Path
    site_name: str
    clif_version: str
    data_dir: Path
    filetype: str
    timezone: str
    data_release: str
    min_cell_size: int
    log_dir: Path
    intermediate_dir: Path
    results_dir: Path
    synthetic: bool
    config_source: str

    @property
    def workspace_name(self) -> str:
        return self.root.name

    @property
    def candidates_dir(self) -> Path:
        """Where steps stage tables and figures for the release check (inside results)."""
        return self.results_dir / CANDIDATES_DIRNAME

    @property
    def release_dir(self) -> Path:
        """output/final_no_phi/ in the repo for real data. Synthetic runs release into the
        results folder instead, so synthetic tables are never mixed with (or committed as) real ones."""
        if self.synthetic:
            return self.results_dir / "final_no_phi"
        return self.root / RELEASE_DIR


def _read_config(root: Path) -> tuple[dict, str]:
    path = root / CONFIG_PATH
    if not path.is_file():
        return {}, ""
    with path.open(encoding="utf-8") as f:
        try:
            return json.load(f), str(path)
        except json.JSONDecodeError as e:
            raise ConfigError(f"{path} is not valid JSON: {e}") from None


def load_project(
    root: Path | None = None,
    synthetic: str | None = None,
    overrides: dict[str, str | None] | None = None,
) -> Project:
    """Resolve settings from config/config.json, then command-line overrides.

    `synthetic="3.0"` or `"2.1"` runs on the synthetic dataset for that version. It needs no
    config.json, ignores the configured workspace folders and uses
    clif_workspace/<repo>__synthetic_v<version>/ so synthetic and real outputs never mix.
    """
    root = (root or find_project_root()).resolve()
    name = read_pyproject(root).get("project", {}).get("name")
    if not name:
        raise ConfigError(f"{root / 'pyproject.toml'} has no [project] name")

    cfg, source = _read_config(root)
    cfg.update({k: v for k, v in (overrides or {}).items() if v})

    if synthetic:
        if synthetic not in SYNTHETIC_ENV:
            raise ConfigError(f"--synthetic must be one of {CLIF_VERSIONS}, got {synthetic!r}")
        env = SYNTHETIC_ENV[synthetic]
        if not os.environ.get(env):
            raise ConfigError(f"--synthetic {synthetic} needs {env} to point at the synthetic data folder")
        cfg.update(site_name="synthetic", clif_version=synthetic, data_directory=os.environ[env],
                   data_release=f"synthetic_clif_v{synthetic}", filetype="parquet")
        cfg.setdefault("timezone", SYNTHETIC_TIMEZONE)
        for key in WORKSPACE_KEYS:
            cfg[key] = ""
        source = source or "synthetic defaults"
    elif not source:
        raise ConfigError(
            f"{root / CONFIG_PATH} not found. Copy config/config_template.json to config/config.json "
            "and fill it in, or run `clifkit init`. For synthetic data use `--synthetic 3.0` or `2.1`."
        )

    missing = [k for k in ("site_name", "clif_version", "data_directory", "timezone") if not cfg.get(k)]
    if missing:
        raise ConfigError(f"Missing setting(s) in {source}: {', '.join(missing)}")
    version = str(cfg["clif_version"])
    if version not in CLIF_VERSIONS:
        raise ConfigError(f"clif_version must be one of {CLIF_VERSIONS}, got {version!r}")
    data_dir = _expand(str(cfg["data_directory"]))
    if not data_dir.is_dir():
        raise ConfigError(f"data_directory is not a folder (is the share mounted?): {data_dir}")
    data_dir = data_dir.resolve()
    try:
        min_cell = int(cfg.get("min_cell_size") or DEFAULT_MIN_CELL_SIZE)
    except (TypeError, ValueError):
        raise ConfigError(f"min_cell_size must be a whole number, got {cfg.get('min_cell_size')!r}") from None
    if min_cell < DEFAULT_MIN_CELL_SIZE:
        raise ConfigError(f"min_cell_size {min_cell} is below the consortium rule (n >= {DEFAULT_MIN_CELL_SIZE})")

    workspace = root.parent / "clif_workspace" / (f"{root.name}__synthetic_v{version}" if synthetic else root.name)
    folders = {}
    for key, sub in WORKSPACE_KEYS.items():
        value = str(cfg.get(key) or "")
        folder = (_expand(value) if value else workspace / sub).resolve()
        if _is_within(folder, root):
            raise ConfigError(f"{key} ({folder}) is inside the project repo; point it outside the repo")
        if _is_within(folder, data_dir):
            raise ConfigError(f"{key} ({folder}) is inside data_directory; core tables are read-only")
        folders[key] = folder

    return Project(
        name=name,
        root=root,
        site_name=str(cfg["site_name"]),
        clif_version=version,
        data_dir=data_dir,
        filetype=str(cfg.get("filetype") or "parquet"),
        timezone=str(cfg["timezone"]),
        data_release=str(cfg.get("data_release") or "unspecified"),
        min_cell_size=min_cell,
        log_dir=folders["output_directory"],
        intermediate_dir=folders["intermediate_directory"],
        results_dir=folders["results_directory"],
        synthetic=bool(synthetic),
        config_source=source,
    )
