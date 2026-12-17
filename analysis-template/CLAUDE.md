# CLIF project conventions
- Python: use uv (uv add, uv run). Never pip install. clifpy: `uv add clifpy "polars<2"`.
- R: use uvr (uvr add, uvr sync, uvr run). Never install.packages().
- Develop against synthetic CLIF data only; never real patient data in an agent session.
- Synthetic data: the synthetic_clif release has a 10k-hospitalization dataset per version
  (https://github.com/Common-Longitudinal-ICU-data-Format/synthetic_clif/releases):
  CLIF 3.0 in synth_clif_10k.tar.gz (36 tables; lowercase codes, e.g. imv, hfnc),
  CLIF 2.1 in synth_clif_10k_clif2.1.tar.gz (28 tables; mixed case, e.g. IMV, High Flow NC).
  Read the folders from CLIF_SYNTH_DATA_V3_0 / CLIF_SYNTH_DATA_V2_1 (set in the CLIF cloud
  environment; set them yourself elsewhere). Never hard-code the paths.
- Test every script against both datasets. clifpy reads either: from_file(..., clif_version="3.0" or "2.1").

## Data zones (SOP.md in clif-cloud-env's project-template)
- Read core tables in place with ctx.table_path(); never copy them.
- Row-level files go through ctx.write_intermediate() / clifkit_write_intermediate():
  offsets from admission instead of dates, ages top-coded at 90, no geography. Every
  `allow` needs a reason in the README.
- Results go through ctx.write_result(); only `release=True` tables reach
  output/final_no_phi/, and only if every count is 0 or >= min_cell_size (n >= 10).
- Never write into the repo except through the release check. config/config.json stays local.

## CLIF version tolerance (default for all scripts)
- Unless the user or project declares otherwise, the declared target is BOTH
  CLIF 2.1 and 3.0. Treat this as the version answer the clif-icu skill asks for.
- Take the data version from an explicit setting (config/CLI arg, e.g.
  clif_version = "2.1" | "3.0"); never infer it from value casing.
- Map categories through explicit, version-scoped lookups built from each
  version's mCIDE (e.g. 2.1 "High Flow NC" -> 3.0 "hfnc"), not blanket
  lowercasing. Normalize comparison keys (case/whitespace) consistently,
  keep source values, and report unknown categories instead of dropping them.
- Handle table/column renames between versions with an explicit rename map.
  If a feature exists in only one version, guard it and fail with a clear message.
- Report which versions were actually executed vs. only reviewed.

## Cross-platform (Windows, macOS, Linux)
- Paths: pathlib (Python) / file.path() (R); no hard-coded separators,
  drive letters or absolute paths; data dir comes from config or env var.
- Entry points are Python/R (`uv run ...`, `uvr run ...`), not bash-only.
  Document commands for both bash/zsh and PowerShell when they differ.
- Read/write text with explicit UTF-8; set timezones explicitly; match
  filename case exactly; no shell-specific tools inside scripts.
- Parallelism: guard Python multiprocessing with if __name__ == "__main__";
  in R avoid fork-only workers (use PSOCK / future::multisession).
- Report an OS as tested only if scripts actually ran there; otherwise say "reviewed".
