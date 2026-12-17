# CLIF analysis template

A CLIF project that runs with `git clone` and one command, in Python and R, and keeps every
file in the data zones of the local project SOP (`project-template/SOP.md` in
[clif-cloud-env](https://github.com/AartikSarma/clif-cloud-env)).

```bash
git clone <this repo> && cd <this repo>
uv run run.py
```

That installs the locked Python packages (uv) and R packages (uvr), runs every step in
`pyproject.toml`'s `[tool.clifkit] steps`, writes `run_manifest.json`, and runs the
release check.

## Set up a site (once per clone)

1. Install [uv](https://docs.astral.sh/uv/) and [uvr](https://github.com/nbafrank/uvr),
   then R with `uvr r install 4.5.2`.
2. Write `config/config.json` (git-ignored; it holds local paths):
   ```bash
   uv run clifkit init --site-name mysite --clif-version 3.0 --data-dir /path/to/clif --timezone US/Central --data-release 2026-10
   ```
   or copy `config/config_template.json` and fill it in. Leave the three output folders
   empty to use `../clif_workspace/<repo>/`, or point them at a folder on an encrypted
   disk, outside the repo and outside the data folder.
3. Run `uv run clifkit protect` and add the folders it lists to `~/.clif/phi-paths`.
   `--claude-deny` also adds Claude Code deny rules for them. Neither stops a script that
   Claude runs from opening them, so never run an agent session against real data.

## Where files go

| Zone | Where | In a step |
|------|-------|-----------|
| 1. Core tables | `data_directory`, read in place | `ctx.table_path("vitals")` / `clifkit_table_path(ctx, "vitals")` |
| 2. Intermediate | `../clif_workspace/<repo>/intermediate` | `ctx.write_intermediate(df, name)` / `clifkit_write_intermediate(ctx, df, name)` |
| 3. Results | `../clif_workspace/<repo>/results` | `ctx.write_result(df, name)` / `clifkit_write_result(ctx, df, name)` |
| 4. Release | `output/final_no_phi/<site>_<name>`, committed after review | `release=True` on `write_result` |

Keep the workspace on an encrypted disk.

## Writing steps

- **Python:** `ctx = clifkit.context()`. **R:** `source(file.path("R", "clifkit.R"))`, then
  `ctx <- clifkit_context()`.
- **Intermediates carry no PHI.** The write is refused for date, time, geography or
  identifier columns, and ages over 90. Join keys such as `hospitalization_id` are fine.
  Convert times to offsets from admission (`clifkit.to_offsets(df)`), top-code ages
  (`clifkit.top_code_age(df)`), and drop geography before writing. If a column is truly
  needed, pass `allow=[...]` and write the reason in this README.
- **Released tables need a count column** named `n`, `n_*`, `*_n` or `count*`. The release
  is blocked if any count is from 1 to `min_cell_size - 1` (n ≥ 10), or if a table has
  identifier, date or geography columns or ages over 90. Nothing is rewritten for you:
  collapse categories and run again, as `02_discharge.R` does. Figures are released but
  flagged for review. Counts that can be recovered by subtraction are not caught, so a
  person reviews every released file before it is committed.
- **Both CLIF versions:** read the version from `ctx.clif_version` and map categories
  explicitly, as the example steps do. Test with:
  ```bash
  uv run run.py --synthetic 3.0
  uv run run.py --synthetic 2.1
  ```
  These need `CLIF_SYNTH_DATA_V3_0` / `CLIF_SYNTH_DATA_V2_1` (set in the CLIF cloud
  environment) but no `config.json`. Synthetic runs write everything, including the
  release, to `../clif_workspace/<repo>__synthetic_v<version>/`, never into the repo.

## The example

- `analysis/01_cohort.py` (Python) flags hospitalizations with invasive mechanical
  ventilation, top-codes ages, writes the cohort as an intermediate and releases IMV counts
  by age group.
- `analysis/02_discharge.R` (R) maps 2.1 discharge categories to the 3.0 vocabulary, folds
  categories with fewer than `min_cell_size` hospitalizations in either group into `other`,
  and releases discharge category by IMV status.

Both versions of the synthetic data produce identical released tables.
