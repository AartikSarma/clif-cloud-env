"""What an analysis step sees. The runner passes everything through CLIFKIT_* environment
variables, so Python and R steps get identical settings."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from .phi import phi_columns

ENV = {
    "project": "CLIFKIT_PROJECT",
    "site_name": "CLIFKIT_SITE_NAME",
    "clif_version": "CLIFKIT_CLIF_VERSION",
    "data_dir": "CLIFKIT_DATA_DIR",
    "filetype": "CLIFKIT_FILETYPE",
    "timezone": "CLIFKIT_TIMEZONE",
    "log_dir": "CLIFKIT_LOG_DIR",
    "intermediate_dir": "CLIFKIT_INTERMEDIATE_DIR",
    "results_dir": "CLIFKIT_RESULTS_DIR",
    "candidates_dir": "CLIFKIT_CANDIDATES_DIR",
    "min_cell_size": "CLIFKIT_MIN_CELL_SIZE",
    "synthetic": "CLIFKIT_SYNTHETIC",
}


class DataZoneError(RuntimeError):
    """A table breaks the data-zone rules (e.g. PHI-shaped columns in an intermediate)."""


def _write(df, path: Path, fmt: str) -> None:
    polars = hasattr(df, "write_parquet")
    if fmt == "parquet":
        df.write_parquet(path) if polars else df.to_parquet(path, index=False)
    else:
        if polars:
            df.write_csv(path)
        else:
            df.to_csv(path, index=False, encoding="utf-8")


@dataclass(frozen=True)
class Context:
    project: str
    site_name: str
    clif_version: str
    data_dir: Path
    filetype: str
    timezone: str
    log_dir: Path
    intermediate_dir: Path
    results_dir: Path
    candidates_dir: Path
    min_cell_size: int
    synthetic: bool

    # Zone 1: core tables, read in place
    def table_path(self, table: str) -> Path:
        """Path to a CLIF table, e.g. table_path("hospitalization")."""
        p = self.data_dir / f"clif_{table}.{self.filetype}"
        if not p.exists():
            raise FileNotFoundError(f"CLIF table {table!r} not found at {p}")
        return p

    def clifpy_kwargs(self) -> dict:
        """Arguments for clifpy.ClifOrchestrator(**ctx.clifpy_kwargs())."""
        return {"data_directory": str(self.data_dir), "filetype": self.filetype,
                "timezone": self.timezone, "output_directory": str(self.log_dir)}

    # Zone 2: intermediates
    def intermediate_path(self, name: str) -> Path:
        """A file in intermediate_directory. Prefer write_intermediate(), which checks for PHI."""
        return self.intermediate_dir / name

    def write_intermediate(self, df, name: str, allow=()) -> Path:
        """Write a parquet file to intermediate_directory after checking for PHI-shaped columns.

        Join keys such as hospitalization_id are fine. Dates, times, geography, direct
        identifiers and ages over 90 are refused unless listed in `allow`; record the reason
        for every allowed column in the README.
        """
        flagged = phi_columns(df, allow)
        if flagged:
            detail = ", ".join(f"{c} ({r})" for c, r in flagged.items())
            raise DataZoneError(
                f"Not writing {name}: possible PHI in {detail}. Reduce it in memory "
                "(clifkit.to_offsets, clifkit.top_code_age, drop geography) or pass allow=[...] "
                "and record the reason in the README."
            )
        if not name.endswith(".parquet"):
            name += ".parquet"
        path = self.intermediate_path(name)
        _write(df, path, "parquet")
        return path

    # Zone 3: results
    def results_path(self, name: str) -> Path:
        """A file in results_directory (tables, figures, model outputs; not released)."""
        return self.results_dir / name

    def write_result(self, df, name: str, release: bool = False) -> Path:
        """Write a final table as CSV to results_directory.

        release=True also stages it for the release check, which copies it to
        output/final_no_phi/ only if it passes. Every released file is reviewed by a person.
        """
        if not name.endswith(".csv"):
            name += ".csv"
        path = self.results_path(name)
        _write(df, path, "csv")
        if release:
            _write(df, self.candidates_dir / name, "csv")
        return path

    def release_path(self, name: str) -> Path:
        """Where to save a figure or text file that should go through the release check."""
        return self.candidates_dir / name

    # Names from clifkit 0.1, kept so existing steps keep working.
    def local_path(self, name: str) -> Path:
        return self.intermediate_path(name)

    def save_shareable(self, df, name: str) -> Path:
        return self.write_result(df, name, release=True)


def context_env(project) -> dict[str, str]:
    values = {
        "project": project.name,
        "site_name": project.site_name,
        "clif_version": project.clif_version,
        "data_dir": str(project.data_dir),
        "filetype": project.filetype,
        "timezone": project.timezone,
        "log_dir": str(project.log_dir),
        "intermediate_dir": str(project.intermediate_dir),
        "results_dir": str(project.results_dir),
        "candidates_dir": str(project.candidates_dir),
        "min_cell_size": str(project.min_cell_size),
        "synthetic": "1" if project.synthetic else "0",
    }
    return {ENV[k]: v for k, v in values.items()}


def context() -> Context:
    """Call from inside a step run by `clifkit run` / `uv run run.py`."""
    missing = [v for v in ENV.values() if not os.environ.get(v)]
    if missing:
        raise RuntimeError(
            "This step must be run through the project runner (`uv run run.py`), "
            f"which sets {', '.join(missing)}"
        )
    e = {k: os.environ[v] for k, v in ENV.items()}
    paths = ("data_dir", "log_dir", "intermediate_dir", "results_dir", "candidates_dir")
    return Context(
        **{k: Path(v) if k in paths else v for k, v in e.items() if k not in ("min_cell_size", "synthetic")},
        min_cell_size=int(e["min_cell_size"]),
        synthetic=e["synthetic"] == "1",
    )
