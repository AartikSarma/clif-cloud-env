# clif-cloud-env

A ready-made [Claude Code cloud environment](https://code.claude.com/docs/en/claude-code-on-the-web)
for CLIF (Common Longitudinal ICU data Format) research. Every new cloud session starts with:

- **Synthetic CLIF data in both versions**: the 10,000-hospitalization datasets from the
  [synthetic_clif](https://github.com/Common-Longitudinal-ICU-data-Format/synthetic_clif)
  v0.8.0 release (parquet, no PHI):
  - CLIF 3.0 at `/opt/clif/synth_clif_10k_v3.0` (36 tables)
  - CLIF 2.1 at `/opt/clif/synth_clif_10k_v2.1` (28 tables)
- **Python with uv**, plus [clifpy](https://pypi.org/project/clifpy/) preinstalled in `/opt/clif/venv`.
- **R with [uvr](https://github.com/nbafrank/uvr)** (v0.4.8) and R 4.5.2. Packages install
  from Posit Package Manager's prebuilt Linux binaries, so they take seconds instead of compiling.
- **The CLIF skills plugin** ([`clif-icu`](https://github.com/Common-Longitudinal-ICU-data-Format/skills)):
  the clif-icu skill, PHI-guard hooks and three review agents.
- **A `CLAUDE.md` with shared defaults**: uv for Python, uvr for R, scripts that work on
  both CLIF 2.1 and 3.0, and scripts that run on Windows, macOS and Linux.

## Set it up (about 5 minutes, once per person)

1. Open [claude.ai/code](https://claude.ai/code), open the cloud environment menu, and add a
   new environment. Name it something like `CLIF research`.
2. **Network access:** choose limited access, keep package managers allowed, and add every
   host in [`allowed-hosts.txt`](allowed-hosts.txt):
   ```
   cran.r-project.org
   cloud.r-project.org
   packagemanager.posit.co
   cdn.posit.co
   bioconductor.org
   rspm-sync.rstudio.com
   ```
   `rspm-sync.rstudio.com` is the one people miss: Posit Package Manager redirects binary
   downloads there. Without it, every R package falls back to compiling from source, and
   some (such as arrow) fail.
3. **Environment variables:** add
   ```
   CLIF_SYNTH_DATA=/opt/clif/synth_clif_10k_v3.0
   CLIF_SYNTH_DATA_V3_0=/opt/clif/synth_clif_10k_v3.0
   CLIF_SYNTH_DATA_V2_1=/opt/clif/synth_clif_10k_v2.1
   ```
4. **Setup script:** paste the whole of [`setup.sh`](setup.sh).
5. Save, then start a new session on this environment. Check it worked:
   ```bash
   uvr --version && ls $CLIF_SYNTH_DATA_V3_0 | wc -l && ls $CLIF_SYNTH_DATA_V2_1 | wc -l && /opt/clif/venv/bin/python -c "import clifpy; print(clifpy.__version__)"
   ```
   The `clif-icu` skill should also show up in the session's skills list.

The setup script runs each time a fresh session container starts and usually adds under 2 minutes.
If it fails, the session won't start. Fix it under the environment's Edit → Setup script.

## Use the conventions in a study repo

Allowed hosts and setup scripts belong to each person's environment, but the plugin and the
coding rules can travel with your code. Copy [`project-template/`](project-template) into the
root of a study repository:

- `CLAUDE.md`: the uv/uvr, CLIF 2.1/3.0 and cross-platform rules, without the cloud-only paths.
- `.claude/settings.json`: turns on the `clif-icu` plugin for anyone who opens the repo in
  Claude Code, on a laptop or in the cloud.
- `.claude/agents/`: four review agents for study work:
  - `scientific-accuracy-reviewer`: statistics and study design in CLIF analysis code
    (time zero, look-ahead, competing risks, version mapping, multi-site pooling).
  - `scientific-readability-reviewer`: whether a referee or another site's analyst can
    follow what the code does and why.
  - `citation-verifier`: checks every citation in a LaTeX, Quarto or R Markdown document
    against its `.bib` file and PubMed, and whether each reference supports its claim.
  - `biomedical-grant-reviewer`: reviews grant sections for clarity, rigor, feasibility and
    impact, with checks specific to multi-site CLIF proposals.
- `SOP.md`: the local project standard operating procedure. Data zones, the four data
  standards, setup steps and a checklist for moving from synthetic to local data.
- `config/config_template.json`: the consortium config with three extra keys,
  `intermediate_directory`, `results_directory` and `min_cell_size`.
- `utils/clif_paths.py` and `utils/clif_paths.R`: load the config, keep intermediates and
  results outside the repo, refuse intermediates with dates, geography or identifiers,
  and check small cells before release.
- `.gitignore` and `.pre-commit-config.yaml`: keep data files and the site config out of git.

For a new study, create the repo from the consortium
[CLIF-Project-Template](https://github.com/Common-Longitudinal-ICU-data-Format/CLIF-Project-Template),
copy `project-template/` over its root (its config template and `.gitignore` are supersets of
the consortium's), then run `pre-commit install`. `SOP.md` has the rest.

## Files

| File | What it is |
|------|------------|
| `setup.sh` | The cloud environment setup script. Self-contained, safe to run more than once. |
| `allowed-hosts.txt` | Hosts the environment must allow (R, CRAN, Posit, Bioconductor). |
| `environment-CLAUDE.md` | A readable copy of the defaults that `setup.sh` writes to `~/.claude/CLAUDE.md`. Keep it in sync with `setup.sh`. (Named so Claude Code doesn't load it as instructions for working on this repo.) |
| `project-template/` | The portable `CLAUDE.md`, plugin settings, SOP, config template, path helpers and commit checks for study repos. |
| `clifkit/` | A one-command runner (`uv run run.py`) for Python and R steps that follows the SOP's data zones and runs the release check. Tested on Windows, macOS and Linux in CI. |
| `analysis-template/` | An example study (Python + R) that runs with `uv run run.py` on `clifkit`, on synthetic CLIF 2.1 and 3.0. |

## Pinned versions

- **uvr v0.4.8:** the installer's "latest version" lookup uses the GitHub API, which cloud
  sessions can't reach, so the version is pinned. To upgrade, change `UVR_VERSION` in `setup.sh`.
- **R 4.5.2:** change it in `setup.sh` to upgrade.
- **synthetic_clif v0.8.0:** change the release tag in `setup.sh` to pick up newer data.
- **`polars<2`:** clifpy 2.1 calls a polars option that polars 2.x removed. Without the pin,
  clifpy warns and falls back to DuckDB. Drop the pin once clifpy supports polars 2.

## Notes

- **Testing both CLIF versions:** run scripts against both data folders. clifpy reads either
  one when you pass `clif_version="3.0"` or `"2.1"` to `from_file()`. clifpy's validator
  reports errors on both datasets, including "High Missingness" in some synthetic columns,
  so treat its output as information, not a pass/fail gate.
- **No real patient data:** this environment is for agent-assisted development on synthetic
  data only. Run on real data yourself, in your own secure environment, with no agent present.
