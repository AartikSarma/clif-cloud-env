"""The release check: the only path from the results folder to output/final_no_phi/.

Steps stage release candidates in <results_directory>/_release_candidates/. `release()`
checks every file there and, only if all pass, rebuilds the release folder from scratch,
naming each file <site>_<name> as release_result() does:

- CSV tables fail if a column looks like a date, time, geography, identifier or name; if a
  value looks like a date; if an age column goes above 90; if there is no count column; or
  if any count is between 1 and min_cell_size - 1 (n >= 10 by default, the consortium rule).
  Small cells are not rewritten: collapse categories or drop the row, then run again.
- Figures and text (png, pdf, svg, md, txt) are copied but marked for human review.
- Anything else (parquet, rds, xlsx, ...) fails the release.

A person reviews every released file before it is committed.
"""

from __future__ import annotations

import csv
import hashlib
import json
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from .config import DEFAULT_MIN_CELL_SIZE
from .phi import AGE_CAP, column_reason, is_age_column

TABLE_EXTS = {".csv"}
REVIEW_EXTS = {".png", ".pdf", ".svg", ".md", ".txt"}
MANIFEST_NAME = "release_manifest.json"

# Count columns: n, n_*, *_n, count, count_*, *_count (same as clif_paths.small_cells, plus count_*)
_COUNT_COL = re.compile(r"^(n|count)$|^(n|count)_|_(n|count)$", re.IGNORECASE)
_DATE_VALUE = re.compile(r"^\d{4}-\d{2}-\d{2}([ T]\d{2}:\d{2}.*)?$")


class ReleaseError(Exception):
    """A candidate failed the check; nothing was released."""


@dataclass
class FileReport:
    name: str  # name in the release folder
    source: str  # name in _release_candidates
    kind: str  # "table" | "needs_human_review"
    rows: int | None = None
    sha256: str = ""
    problems: list[str] = field(default_factory=list)


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _number(value: str) -> float | None:
    try:
        return float(value)
    except ValueError:
        return None


def check_table(src: Path, min_cell_size: int = DEFAULT_MIN_CELL_SIZE) -> FileReport:
    """Check one CSV against the release rules. Problems are listed, not fixed."""
    report = FileReport(name=src.name, source=src.name, kind="table")
    with src.open(newline="", encoding="utf-8-sig") as f:
        reader = csv.reader(f)
        try:
            header = next(reader)
        except StopIteration:
            report.problems.append("empty file")
            return report
        rows = list(reader)
    report.rows = len(rows)
    cols = [c.strip() for c in header]
    for c in cols:
        if reason := column_reason(c, release=True):
            report.problems.append(f"column {c!r} looks like PHI ({reason})")
    count_idx = [i for i, c in enumerate(cols) if _COUNT_COL.search(c)]
    age_idx = [i for i, c in enumerate(cols) if is_age_column(c)]
    if not count_idx:
        report.problems.append("no count column (name it n, n_*, *_n or count*), so small cells can't be checked")
    for r_no, row in enumerate(rows, start=2):
        for i, v in enumerate(row):
            if _DATE_VALUE.match(v.strip()):
                report.problems.append(f"row {r_no}, column {cols[i]!r}: date-like value")
                break
        for i in count_idx:
            n = _number(row[i]) if i < len(row) else None
            if n is not None and 0 < n < min_cell_size:
                report.problems.append(f"row {r_no}, column {cols[i]!r}: count {n:g} is below n={min_cell_size}")
        for i in age_idx:
            a = _number(row[i]) if i < len(row) else None
            if a is not None and a > AGE_CAP:
                report.problems.append(f"row {r_no}, column {cols[i]!r}: age {a:g} above {AGE_CAP}; top-code ages")
    return report


def release(candidates_dir: Path, release_dir: Path, site_name: str,
            min_cell_size: int = DEFAULT_MIN_CELL_SIZE) -> list[FileReport]:
    """Check every candidate; only if all pass, replace release_dir with copies named <site>_<name>."""
    files = sorted(p for p in candidates_dir.rglob("*") if p.is_file()) if candidates_dir.is_dir() else []
    problems: list[str] = []
    for p in files:
        ext = p.suffix.lower()
        if ext not in TABLE_EXTS | REVIEW_EXTS:
            problems.append(f"{p.name}: file type {ext or '(none)'} can't be released; release a CSV table or a figure")
        elif p.parent != candidates_dir:
            problems.append(f"{p.relative_to(candidates_dir)}: put release candidates directly in the candidates folder")
        elif ext in TABLE_EXTS:
            problems += [f"{p.name}: {m}" for m in check_table(p, min_cell_size).problems]
    if problems:
        raise ReleaseError(f"Release blocked, {release_dir} left unchanged:\n  - " + "\n  - ".join(problems))

    # Everything passed: rebuild the release folder so no stale file from an earlier run survives.
    tmp = release_dir.with_name(release_dir.name + ".tmp")
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    reports = []
    for p in files:
        dst = tmp / f"{site_name}_{p.name}"
        shutil.copy2(p, dst)
        if p.suffix.lower() in TABLE_EXTS:
            r = check_table(p, min_cell_size)
        else:
            r = FileReport(name=p.name, source=p.name, kind="needs_human_review")
        r.name, r.sha256 = dst.name, _sha256(dst)
        reports.append(r)
    shutil.rmtree(release_dir, ignore_errors=True)
    tmp.rename(release_dir)
    return reports


def write_release_manifest(release_dir: Path, meta: dict, reports: list[FileReport],
                           min_cell_size: int = DEFAULT_MIN_CELL_SIZE) -> Path:
    manifest = {
        **meta,
        "small_cell_rule": f"every count is 0 or at least {min_cell_size} (min_cell_size)",
        "not_checked": "counts that can be derived by subtraction (complementary suppression) "
        "and what figures show; a person reviews every file before it is committed",
        "files": [
            {k: v for k, v in r.__dict__.items() if k != "problems" and v is not None} for r in reports
        ],
    }
    path = release_dir / MANIFEST_NAME
    path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return path
