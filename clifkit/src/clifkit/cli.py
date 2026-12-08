"""clifkit command line: `run`, `show`, `init`, `protect`."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .config import CLIF_VERSIONS, CONFIG_PATH, DEFAULT_MIN_CELL_SIZE, ConfigError, find_project_root, load_project
from .context import DataZoneError
from .release import ReleaseError
from .runner import run


def _run_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--synthetic", choices=CLIF_VERSIONS, help="run on the synthetic dataset for this CLIF version")
    p.add_argument("--clif-version", choices=CLIF_VERSIONS, help="override clif_version from config.json")
    p.add_argument("--data-dir", help="override data_directory from config.json")


def _load(args):
    return load_project(synthetic=args.synthetic,
                        overrides={"clif_version": args.clif_version, "data_directory": args.data_dir})


def claude_rule_path(path: str) -> str | None:
    """A path in Claude Code permission-rule form: //abs/path, //c/Users/... on Windows.

    Returns None for UNC paths (\\\\server\\share), which have no documented rule syntax.
    """
    p = path.replace("\\", "/")
    if p.startswith("//"):
        return None
    if p.startswith("~/"):
        return p
    if len(p) >= 2 and p[1] == ":":  # Windows drive
        return "//" + p[0].lower() + p[2:]
    if p.startswith("/"):
        return "/" + p
    return None


def add_claude_deny(folders: list[str]) -> list[str]:
    """Deny Claude Code's file tools access to the given folders (~/.claude/settings.json)."""
    rules, skipped = [], []
    for folder in folders:
        r = claude_rule_path(f"{folder}/**")
        (rules if r else skipped).append(r or folder)
    settings = Path.home() / ".claude" / "settings.json"
    data = json.loads(settings.read_text(encoding="utf-8")) if settings.is_file() else {}
    deny = data.setdefault("permissions", {}).setdefault("deny", [])
    for r in rules:
        for tool in ("Read", "Edit"):
            rule = f"{tool}({r})"
            if rule not in deny:
                deny.append(rule)
    settings.parent.mkdir(parents=True, exist_ok=True)
    settings.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    print(f"added Claude Code deny rules to {settings}: {', '.join(rules)}")
    for s in skipped:
        print(f"warning: no Claude Code rule syntax for network path {s}; map it to a drive letter or mount point",
              file=sys.stderr)
    return rules


def init(args) -> int:
    root = find_project_root()
    path = root / CONFIG_PATH
    if path.exists() and not args.force:
        print(f"{path} already exists; use --force to replace it", file=sys.stderr)
        return 1
    template = root / "config" / "config_template.json"
    cfg = json.loads(template.read_text(encoding="utf-8")) if template.is_file() else {}
    cfg.update(
        site_name=args.site_name,
        clif_version=args.clif_version,
        data_directory=args.data_dir,
        filetype=args.filetype,
        timezone=args.timezone,
        data_release=args.data_release,
        min_cell_size=cfg.get("min_cell_size") or DEFAULT_MIN_CELL_SIZE,
    )
    for key in ("output_directory", "intermediate_directory", "results_directory"):
        cfg.setdefault(key, "")
    if not Path(args.data_dir).expanduser().is_dir():
        print(f"warning: {args.data_dir} is not reachable right now (share not mounted?)", file=sys.stderr)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(cfg, indent=4) + "\n", encoding="utf-8")
    print(f"wrote {path} (it holds local paths and is git-ignored; never commit it)")
    print("output folders left empty use ../clif_workspace/<repo>/; keep them on an encrypted disk")
    return 0


def _protected_folders(project) -> list[Path]:
    return [project.data_dir, project.log_dir, project.intermediate_dir, project.results_dir]


def protect(args) -> int:
    project = _load(args)
    folders = _protected_folders(project)
    print("Add these folders to ~/.clif/phi-paths so the clif-icu PHI guard blocks agent reads there:")
    for f in folders:
        print(f"  {f}")
    if args.claude_deny:
        add_claude_deny([str(f) for f in folders])
    print("Deny rules stop Claude Code's file tools, not a script Claude runs: never run an agent on real data.")
    return 0


def show(args) -> int:
    p = _load(args)
    print(f"config       : {p.config_source}")
    for k in ("site_name", "clif_version", "data_dir", "filetype", "timezone", "data_release",
              "min_cell_size", "synthetic"):
        print(f"{k:<13}: {getattr(p, k)}")
    print(f"project      : {p.name} ({p.root})")
    print(f"logs         : {p.log_dir}")
    print(f"intermediate : {p.intermediate_dir}")
    print(f"results      : {p.results_dir}")
    print(f"release      : {p.release_dir}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="clifkit", description="Run CLIF analyses inside the SOP's data zones.")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_run = sub.add_parser("run", help="run the project's steps, then the release check")
    _run_args(p_run)
    p_run.add_argument("--only", nargs="+", help="run only steps whose path contains one of these strings "
                       "(skips the release check)")

    p_show = sub.add_parser("show", help="print the resolved settings and data-zone folders")
    _run_args(p_show)

    p_init = sub.add_parser("init", help=f"write this project's {CONFIG_PATH.as_posix()}")
    p_init.add_argument("--site-name", required=True, help="short site name, e.g. ucmc")
    p_init.add_argument("--clif-version", required=True, choices=CLIF_VERSIONS)
    p_init.add_argument("--data-dir", required=True, help="folder with the clif_*.parquet tables (a share is fine)")
    p_init.add_argument("--timezone", required=True, help="the site's timezone, e.g. US/Central")
    p_init.add_argument("--data-release", default="unspecified", help="name or date of the CLIF data pull")
    p_init.add_argument("--filetype", default="parquet", choices=["parquet", "csv"])
    p_init.add_argument("--force", action="store_true")

    p_prot = sub.add_parser("protect", help="list the folders to add to ~/.clif/phi-paths; "
                            "optionally add Claude Code deny rules for them")
    _run_args(p_prot)
    p_prot.add_argument("--claude-deny", action="store_true",
                        help="add Read/Edit deny rules for the data and workspace folders to ~/.claude/settings.json")

    args = ap.parse_args(argv)
    try:
        if args.cmd == "init":
            return init(args)
        if args.cmd == "show":
            return show(args)
        if args.cmd == "protect":
            return protect(args)
        return run(_load(args), only=args.only)
    except (ConfigError, ReleaseError, DataZoneError) as e:
        print(f"clifkit: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
