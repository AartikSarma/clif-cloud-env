# clifkit

A one-command runner for CLIF analyses in Python and R that keeps every file in the data
zones of the local project SOP ([`project-template/SOP.md`](../project-template/SOP.md)).
It does what `utils/clif_paths.py` does, plus running the steps and the release check for you.

## Data zones

| Zone | Where | clifkit |
|------|-------|---------|
| 1. Core CLIF tables | `data_directory`, read in place | `ctx.table_path("vitals")` |
| 2. Intermediate | `intermediate_directory` (default `../clif_workspace/<repo>/intermediate`) | `ctx.write_intermediate(df, name)` |
| 3. Results | `results_directory` (default `../clif_workspace/<repo>/results`) | `ctx.write_result(df, name)` |
| 4. Release | `output/final_no_phi/` in the repo, committed after review | `ctx.write_result(df, name, release=True)` |
| Logs | `output_directory` (default `../clif_workspace/<repo>/logs`) | `ctx.log_dir`, `ctx.clifpy_kwargs()` |

- **Settings come from the project's `config/config.json`**: the consortium template's
  config plus `intermediate_directory`, `results_directory` and `min_cell_size`. It holds
  local paths, so it is git-ignored. Paths may use environment variables.
- **Workspace folders must be outside the repo and outside `data_directory`.** clifkit
  refuses to run otherwise. Keep them on an encrypted disk.
- **Intermediates carry no PHI.** `write_intermediate()` refuses date, time, geography and
  direct-identifier columns, and ages over 90. Join keys such as `hospitalization_id` are
  fine. If a column is truly needed, pass it in `allow=[...]` and write the reason in the
  README. `clifkit.to_offsets(df)` turns `*_dttm` columns into hours since
  `admission_dttm` (pass `index_col=` for another index time) and
  `clifkit.top_code_age(df)` caps ages at 90.
- **The release check is the only way into `output/final_no_phi/`.** It runs after every
  full run and, only if every candidate passes, rebuilds the folder with files named
  `<site>_<name>` and a `release_manifest.json`. A release is blocked by:
  - any count from 1 to `min_cell_size - 1` (n ≥ 10, the consortium rule). Collapse
    categories and run again; nothing is rewritten for you.
  - date, time, geography, identifier or name columns, date-like values, or ages over 90
  - tables without a count column (`n`, `n_*`, `*_n`, `count*`)
  - row-level formats (parquet, rds, ...)

  Figures and text are copied but flagged for review. The check does **not** catch counts
  that can be recovered by subtraction, or what a figure shows. A person reviews every
  released file before it is committed.
- **Every run writes `run_manifest.json`** to the results folder: git commit, CLIF
  version, data release, lockfile hashes and package versions.

## Synthetic data

`--synthetic 3.0` or `--synthetic 2.1` runs on `$CLIF_SYNTH_DATA_V3_0` / `$CLIF_SYNTH_DATA_V2_1`
without a `config.json`. Everything, including the release, goes to
`../clif_workspace/<repo>__synthetic_v<version>/`, so synthetic tables never land in
`output/final_no_phi/`.

## In a step

```python
import clifkit
ctx = clifkit.context()
hosp = pd.read_parquet(ctx.table_path("hospitalization"))
ctx.write_intermediate(clifkit.to_offsets(cohort), "cohort")   # zone 2, PHI-checked
ctx.write_result(table1, "table1")                              # zone 3 only
ctx.write_result(counts, "imv_by_age", release=True)            # zone 3 + release check
```

R steps read the same settings from the `CLIFKIT_*` environment variables
(`CLIFKIT_DATA_DIR`, `CLIFKIT_INTERMEDIATE_DIR`, `CLIFKIT_RESULTS_DIR`,
`CLIFKIT_CANDIDATES_DIR`, `CLIFKIT_MIN_CELL_SIZE`, ...); see `src/clifkit/context.py`.

## Commands

```bash
clifkit init --site-name ucmc --clif-version 3.0 --data-dir /mnt/clif --timezone US/Central --data-release 2026-10
clifkit show                    # resolved settings and folders
clifkit run                     # what run.py calls
clifkit run --synthetic 2.1     # synthetic CLIF 2.1 data
clifkit run --only 02_          # some steps only; skips the release check
clifkit protect --claude-deny   # list folders for ~/.clif/phi-paths, add Claude Code deny rules
```

Deny rules stop Claude Code's file tools, not a script Claude runs. Never run an agent
session against real data.

## Changes from 0.1

- `~/.config/clif/site.toml` and `init-site` are gone. Settings live in each project's
  `config/config.json` (`clifkit init`), as in the SOP.
- `~/CLIF_output/<project>/{upload_no_phi,local_only_phi}` became the SOP zones above.
- Small cells now block the release instead of being rewritten to `<10`, and the threshold
  comes from `min_cell_size`.
- `ctx.local_path()` and `ctx.save_shareable()` still work. They are now
  `intermediate_path()` and `write_result(..., release=True)`.
- R helpers must use the new `CLIFKIT_*` names (`CLIFKIT_SITE` → `CLIFKIT_SITE_NAME`,
  `CLIFKIT_LOCAL_DIR` → `CLIFKIT_INTERMEDIATE_DIR`, `CLIFKIT_STAGING_DIR` → `CLIFKIT_CANDIDATES_DIR`).
