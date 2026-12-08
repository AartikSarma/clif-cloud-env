import csv
import json
import sys
from pathlib import Path

import pandas as pd
import pytest

from clifkit.config import ConfigError, load_project
from clifkit.context import Context, DataZoneError
from clifkit.phi import phi_columns, to_offsets, top_code_age
from clifkit.release import MANIFEST_NAME, ReleaseError, release, write_release_manifest


def _csv(path: Path, rows: list[list]) -> Path:
    with path.open("w", newline="", encoding="utf-8") as f:
        csv.writer(f).writerows(rows)
    return path


def _repo(tmp_path: Path, config: dict | None = None, steps: list[str] | None = None) -> Path:
    root = tmp_path / "study"
    (root / "config").mkdir(parents=True, exist_ok=True)
    tool = f"\n[tool.clifkit]\nsteps = {json.dumps(steps)}\n" if steps else ""
    (root / "pyproject.toml").write_text(f'[project]\nname = "demo"\n{tool}', encoding="utf-8")
    if config is not None:
        (root / "config" / "config.json").write_text(json.dumps(config), encoding="utf-8")
    return root


def _config(data: Path, **extra) -> dict:
    return {"site_name": "ucmc", "clif_version": "3.0", "data_directory": str(data), "filetype": "parquet",
            "timezone": "US/Central", "output_directory": "", "intermediate_directory": "",
            "results_directory": "", "data_release": "2026-10", "min_cell_size": 10, **extra}


@pytest.fixture
def data(tmp_path):
    d = tmp_path / "clif_data"
    d.mkdir()
    return d


# ---------------------------------------------------------------- config / data zones

def test_workspace_defaults_follow_the_sop(tmp_path, data):
    p = load_project(_repo(tmp_path, _config(data)))
    ws = tmp_path / "clif_workspace" / "study"
    assert (p.log_dir, p.intermediate_dir, p.results_dir) == (ws / "logs", ws / "intermediate", ws / "results")
    assert p.release_dir == tmp_path / "study" / "output" / "final_no_phi"
    assert (p.site_name, p.data_release, p.min_cell_size) == ("ucmc", "2026-10", 10)


def test_configured_folders_and_env_vars_are_used(tmp_path, data, monkeypatch):
    monkeypatch.setenv("ENC_DISK", str(tmp_path / "enc"))
    p = load_project(_repo(tmp_path, _config(data, results_directory="$ENC_DISK/results")))
    assert p.results_dir == (tmp_path / "enc" / "results").resolve()


@pytest.mark.parametrize("where,msg", [("repo", "inside the project repo"), ("data", "inside data_directory")])
def test_workspace_inside_repo_or_data_refused(tmp_path, data, where, msg):
    target = tmp_path / "study" / "out" if where == "repo" else data / "out"
    with pytest.raises(ConfigError, match=msg):
        load_project(_repo(tmp_path, _config(data, intermediate_directory=str(target))))


def test_missing_config_explains_fix(tmp_path):
    with pytest.raises(ConfigError, match="config_template.json"):
        load_project(_repo(tmp_path))


def test_min_cell_size_below_consortium_rule_refused(tmp_path, data):
    with pytest.raises(ConfigError, match="n >= 10"):
        load_project(_repo(tmp_path, _config(data, min_cell_size=5)))


def test_bad_version_rejected(tmp_path, data):
    with pytest.raises(ConfigError, match="clif_version"):
        load_project(_repo(tmp_path, _config(data, clif_version="2.0")))


def test_synthetic_runs_need_no_config_and_get_their_own_workspace(tmp_path, monkeypatch):
    synth = tmp_path / "synth21"
    synth.mkdir()
    monkeypatch.setenv("CLIF_SYNTH_DATA_V2_1", str(synth))
    p = load_project(_repo(tmp_path), synthetic="2.1")
    assert (p.site_name, p.clif_version, p.data_dir, p.synthetic) == ("synthetic", "2.1", synth.resolve(), True)
    assert p.results_dir == tmp_path / "clif_workspace" / "study__synthetic_v2.1" / "results"
    assert p.release_dir == p.results_dir / "final_no_phi"  # never into the repo


def test_synthetic_ignores_configured_real_folders(tmp_path, data, monkeypatch):
    synth = tmp_path / "synth30"
    synth.mkdir()
    monkeypatch.setenv("CLIF_SYNTH_DATA_V3_0", str(synth))
    p = load_project(_repo(tmp_path, _config(data, results_directory=str(tmp_path / "real"))), synthetic="3.0")
    assert "study__synthetic_v3.0" in str(p.results_dir)


# ---------------------------------------------------------------- release check

@pytest.fixture
def dirs(tmp_path):
    cand = tmp_path / "results" / "_release_candidates"
    cand.mkdir(parents=True)
    return cand, tmp_path / "study" / "output" / "final_no_phi"


def test_small_counts_block_release(dirs):
    cand, rel = dirs
    _csv(cand / "t.csv", [["group", "n", "pct"], ["a", "120", "92.3"], ["b", "9", "6.9"], ["c", "0", "0"]])
    with pytest.raises(ReleaseError, match=r"row 3, column 'n': count 9 is below n=10"):
        release(cand, rel, "ucmc")
    assert not rel.exists()


def test_zero_and_ten_pass_and_files_get_site_prefix(dirs):
    cand, rel = dirs
    _csv(cand / "t.csv", [["group", "n"], ["a", "10"], ["b", "0"]])
    reports = release(cand, rel, "ucmc")
    assert [p.name for p in rel.iterdir()] == ["ucmc_t.csv"]
    assert (reports[0].name, reports[0].source, reports[0].rows) == ("ucmc_t.csv", "t.csv", 2)


def test_min_cell_size_from_config(dirs):
    cand, rel = dirs
    _csv(cand / "t.csv", [["n"], ["15"]])
    with pytest.raises(ReleaseError, match="below n=20"):
        release(cand, rel, "ucmc", min_cell_size=20)


def test_count_column_name_variants(dirs):
    cand, rel = dirs
    _csv(cand / "t.csv", [["n_imv", "deaths_n", "count_total", "N", "age_mean"], ["50", "10", "3", "40", "4.0"]])
    with pytest.raises(ReleaseError) as e:
        release(cand, rel, "ucmc")
    assert "count_total" in str(e.value) and "n_imv" not in str(e.value)


@pytest.mark.parametrize("col", ["hospitalization_id", "patient_id", "admission_dttm", "birth_date",
                                 "discharge_name", "zipcode_five_digit", "county_code", "census_tract", "mrn"])
def test_phi_columns_block_release(dirs, col):
    cand, rel = dirs
    _csv(cand / "t.csv", [[col, "n"], ["x", "50"]])
    with pytest.raises(ReleaseError, match=col):
        release(cand, rel, "ucmc")


def test_date_values_and_old_ages_block_release(dirs):
    cand, rel = dirs
    _csv(cand / "t.csv", [["group", "age_median", "n"], ["2024-03-01 10:15", "60", "50"], ["b", "93", "50"]])
    with pytest.raises(ReleaseError) as e:
        release(cand, rel, "ucmc")
    assert "date-like" in str(e.value) and "age 93 above 90" in str(e.value)


def test_table_without_count_column_blocks_release(dirs):
    cand, rel = dirs
    _csv(cand / "t.csv", [["group", "mean_los"], ["a", "6.2"]])
    with pytest.raises(ReleaseError, match="no count column"):
        release(cand, rel, "ucmc")


def test_row_level_formats_block_release(dirs):
    cand, rel = dirs
    (cand / "cohort.parquet").write_bytes(b"x")
    with pytest.raises(ReleaseError, match="parquet"):
        release(cand, rel, "ucmc")


def test_one_bad_file_blocks_everything_and_keeps_old_release(dirs):
    cand, rel = dirs
    rel.mkdir(parents=True)
    (rel / "ucmc_old.csv").write_text("n\n50\n")
    _csv(cand / "good.csv", [["n"], ["50"]])
    _csv(cand / "bad.csv", [["patient_id", "n"], ["p1", "50"]])
    with pytest.raises(ReleaseError):
        release(cand, rel, "ucmc")
    assert [p.name for p in rel.iterdir()] == ["ucmc_old.csv"]


def test_release_is_rebuilt_figures_flagged_and_manifest_written(dirs):
    cand, rel = dirs
    rel.mkdir(parents=True)
    (rel / "ucmc_stale.csv").write_text("n\n50\n")
    _csv(cand / "t.csv", [["n"], ["50"]])
    (cand / "fig.png").write_bytes(b"\x89PNG")
    reports = release(cand, rel, "ucmc")
    write_release_manifest(rel, {"project": "p"}, reports)
    assert sorted(p.name for p in rel.iterdir()) == sorted(["ucmc_fig.png", "ucmc_t.csv", MANIFEST_NAME])
    m = json.loads((rel / MANIFEST_NAME).read_text())
    assert {f["name"]: f["kind"] for f in m["files"]} == {"ucmc_fig.png": "needs_human_review", "ucmc_t.csv": "table"}
    assert all(len(f["sha256"]) == 64 for f in m["files"])


# ---------------------------------------------------------------- intermediates and PHI helpers

def _ctx(tmp_path: Path) -> Context:
    dirs = {k: tmp_path / k for k in ("log_dir", "intermediate_dir", "results_dir")}
    for d in dirs.values():
        d.mkdir()
    cand = dirs["results_dir"] / "_release_candidates"
    cand.mkdir()
    return Context(project="demo", site_name="ucmc", clif_version="3.0", data_dir=tmp_path, filetype="parquet",
                   timezone="US/Central", candidates_dir=cand, min_cell_size=10, synthetic=False, **dirs)


def test_write_intermediate_refuses_dates_and_geography(tmp_path):
    ctx = _ctx(tmp_path)
    df = pd.DataFrame({"hospitalization_id": ["h1"], "admission_dttm": pd.to_datetime(["2024-01-01"]),
                       "zipcode_five_digit": ["60637"]})
    with pytest.raises(DataZoneError, match="admission_dttm.*zipcode_five_digit"):
        ctx.write_intermediate(df, "cohort")
    assert not list(ctx.intermediate_dir.iterdir())


def test_write_intermediate_keeps_join_keys_and_allowed_columns(tmp_path):
    ctx = _ctx(tmp_path)
    df = pd.DataFrame({"hospitalization_id": ["h1"], "icu_in_dttm": pd.to_datetime(["2024-01-01"])})
    path = ctx.write_intermediate(df, "cohort", allow=["icu_in_dttm"])
    assert path == ctx.intermediate_dir / "cohort.parquet" and path.exists()


def test_ages_over_90_flagged_until_top_coded():
    df = pd.DataFrame({"age_at_admission": [45, 97]})
    assert "age_at_admission" in phi_columns(df)
    assert phi_columns(top_code_age(df)) == {}


def test_offsets_count_from_admission_by_default():
    df = pd.DataFrame({"admission_dttm": pd.to_datetime(["2024-01-01 00:00"]),
                       "recorded_dttm": pd.to_datetime(["2024-01-01 06:30"])})
    out = to_offsets(df)
    assert list(out.columns) == ["recorded_offset_h"] and out["recorded_offset_h"].iloc[0] == 6.5


def test_write_result_stages_release_candidates_only_when_asked(tmp_path):
    ctx = _ctx(tmp_path)
    df = pd.DataFrame({"group": ["a"], "n": [50]})
    ctx.write_result(df, "internal")
    ctx.write_result(df, "shared", release=True)
    assert sorted(p.name for p in ctx.results_dir.glob("*.csv")) == ["internal.csv", "shared.csv"]
    assert [p.name for p in ctx.candidates_dir.iterdir()] == ["shared.csv"]


# ---------------------------------------------------------------- end to end

STEP = """
import pandas as pd, clifkit
ctx = clifkit.context()
ctx.write_intermediate(pd.DataFrame({"hospitalization_id": ["h1", "h2"]}), "cohort")
ctx.write_result(pd.DataFrame({"group": ["a", "b"], "n": [40, 25]}), "counts", release=True)
"""


def _run_repo(tmp_path, config):
    root = _repo(tmp_path, config, steps=["analysis/01_step.py"])
    (root / "analysis").mkdir()
    (root / "analysis" / "01_step.py").write_text(STEP, encoding="utf-8")
    return root


def test_run_end_to_end_releases_into_repo(tmp_path, data, monkeypatch):
    from clifkit.cli import main
    root = _run_repo(tmp_path, _config(data))
    monkeypatch.chdir(root)
    assert main(["run"]) == 0
    ws = tmp_path / "clif_workspace" / "study"
    assert (ws / "intermediate" / "cohort.parquet").exists()
    assert (ws / "results" / "counts.csv").exists()
    meta = json.loads((ws / "results" / "run_manifest.json").read_text())
    assert (meta["site_name"], meta["data_release"], meta["clif_version"]) == ("ucmc", "2026-10", "3.0")
    assert meta["packages"]["pandas"]
    released = root / "output" / "final_no_phi"
    assert sorted(p.name for p in released.iterdir()) == [MANIFEST_NAME, "ucmc_counts.csv"]


def test_run_only_skips_release(tmp_path, data, monkeypatch, capsys):
    from clifkit.cli import main
    root = _run_repo(tmp_path, _config(data))
    monkeypatch.chdir(root)
    assert main(["run", "--only", "01_"]) == 0
    assert not (root / "output").exists()
    assert "release check was skipped" in capsys.readouterr().out


def test_failing_step_releases_nothing(tmp_path, data, monkeypatch):
    from clifkit.cli import main
    root = _run_repo(tmp_path, _config(data))
    (root / "analysis" / "01_step.py").write_text("raise SystemExit(3)\n", encoding="utf-8")
    monkeypatch.chdir(root)
    assert main(["run"]) == 3
    assert not (root / "output").exists()


# ---------------------------------------------------------------- init / protect

def test_init_writes_config_from_template(tmp_path, data, monkeypatch):
    from clifkit.cli import main
    root = _repo(tmp_path)
    (root / "config" / "config_template.json").write_text(json.dumps({"site_name": "X", "extra_key": 1}))
    monkeypatch.chdir(root)
    args = ["init", "--site-name", "ucmc", "--clif-version", "2.1", "--data-dir", str(data), "--timezone", "US/Eastern"]
    assert main(args) == 0
    cfg = json.loads((root / "config" / "config.json").read_text())
    assert (cfg["site_name"], cfg["clif_version"], cfg["extra_key"], cfg["min_cell_size"]) == ("ucmc", "2.1", 1, 10)
    assert load_project(root).timezone == "US/Eastern"
    assert main(args) == 1  # no overwrite without --force


@pytest.mark.parametrize("path,rule", [
    ("/mnt/clif/**", "//mnt/clif/**"),
    ("~/clif_workspace/**", "~/clif_workspace/**"),
    ("C:\\Users\\alice\\clif/**", "//c/Users/alice/clif/**"),
    ("\\\\server\\share\\clif/**", None),
])
def test_claude_rule_paths(path, rule):
    from clifkit.cli import claude_rule_path
    assert claude_rule_path(path) == rule


def test_protect_adds_deny_rules_for_data_and_workspace(tmp_path, data, monkeypatch):
    from clifkit.cli import claude_rule_path, main
    root = _repo(tmp_path, _config(data))
    monkeypatch.chdir(root)
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    settings = tmp_path / "home" / ".claude" / "settings.json"
    settings.parent.mkdir(parents=True)
    settings.write_text('{"model": "x", "permissions": {"deny": ["Read(//etc/**)"]}}')
    assert main(["protect", "--claude-deny"]) == 0
    assert main(["protect", "--claude-deny"]) == 0  # idempotent
    s = json.loads(settings.read_text())
    assert s["model"] == "x"
    p = load_project(root)
    expected = ["Read(//etc/**)"]
    for folder in (p.data_dir, p.log_dir, p.intermediate_dir, p.results_dir):
        r = claude_rule_path(f"{folder}/**")
        expected += [f"Read({r})", f"Edit({r})"]
    assert s["permissions"]["deny"] == expected


def test_context_outside_runner_explains(monkeypatch):
    import clifkit
    from clifkit.context import ENV
    for v in ENV.values():
        monkeypatch.delenv(v, raising=False)
    with pytest.raises(RuntimeError, match="uv run run.py"):
        clifkit.context()
