# Plan: hpc-sim solver-agnostic HPC simulation manager
Generated: 2026-03-08
Test command: conda run -n hpc-sim pytest tests/ -x -q

## Phase 1 — Sweep generator + DB wiring
**Files to create/modify:**
- `src/hpc_sim/sweep.py` (create)
- `src/hpc_sim/core/db.py` (add missing `get_all_cases()` alias)
- `tests/test_sweep.py` (create)

**What to implement:**
`SweepGenerator` reads a YAML config with a `parameters` block (lists of values per key) and expands all combinations via `itertools.product`, generating one `case_id` per combination and bulk-inserting into `CaseDatabase`. Also fix the `get_all_cases()` method missing from `CaseDatabase` (engine calls it but only `list_cases()` exists).

**Success test:** `tests/test_sweep.py::test_sweep_generates_cases` — load a 3-param YAML (2×3×2 = 12 combos), call `SweepGenerator.generate()`, assert DB contains 12 cases with correct parameter dicts and state `"created"`.

**Status:** done

---

## Phase 2 — PBS script generation + HPC submit pipeline
**Files to create/modify:**
- `src/hpc_sim/jobscript.py` (create)
- `src/hpc_sim/submitter.py` (create)
- `tests/test_jobscript.py` (create)

**What to implement:**
`JobScriptGenerator` renders a Jinja2 PBS (or Slurm) template from `SchedulerConfig` + `SolverAdapter` attributes (`run_script`, `ncpus`, `walltime`). `Submitter` wraps `PBSManager.submit_batch()`: iterates GENERATED cases from DB, uploads via `TransferManager`, writes the PBS script to the remote case dir, calls `submit_batch`, and updates DB states to SUBMITTED.

**Success test:** `tests/test_jobscript.py::test_pbs_script_contains_solver_command` — instantiate `JobScriptGenerator` with `OpenFOAMAdapter` + default `SchedulerConfig`, render a script, assert it contains `bash Allrun` and the correct `#PBS -l select=` directive.

**Status:** pending

---

## Phase 3 — Convergence monitor (new DB-backed, replaces broken monitor.py)
**Files to create/modify:**
- `src/hpc_sim/convergence.py` (create)
- `tests/test_convergence.py` (create)

**What to implement:**
`ConvergenceMonitor` iterates SUBMITTED/RUNNING cases from DB, fetches log tails via `SSHExecutor`, calls `OpenFOAMAdapter.parse_log()` to obtain `SolverLog`, and calls `db.bulk_update_progress()` + `db.set_results()`. Auto-detects stalled cases (no `latest_time` progress over N polls) and WALLTIME cases from `SolverLog.error_message`. Does NOT import from the broken `core.case` / `core.monitor` path.

**Success test:** `tests/test_convergence.py::test_parse_log_extracts_residuals` — feed a synthetic OpenFOAM log string (with `Time =`, `Solving for`, `End`) to `OpenFOAMAdapter.parse_log()`, assert residuals dict has the right fields, `converged=True`, and `latest_time` is correct.

**Status:** pending

---

## Phase 4 — Selective download + CSV/Parquet export
**Files to create/modify:**
- `src/hpc_sim/exporter.py` (create)
- `tests/test_exporter.py` (create)

**What to implement:**
`ResultExporter` reads all cases from DB via `db.to_dataframe()`, expands the `parameters` JSON column into individual columns, and writes to CSV or Parquet (pandas). Separately, `SelectiveDownloader` wraps `LazyFetcher` with a filter API: `download(cases=None, fields=None, patterns=None, logs_only=False)` to avoid full-directory rsync. Cases default to all COMPLETED cases if `None`.

**Success test:** `tests/test_exporter.py::test_export_csv_round_trip` — create an in-memory DB with 5 cases (with `parameters` and `results`), call `ResultExporter.to_csv(tmp_path / "out.csv")`, reload with `pd.read_csv`, assert column count and row count are correct.

**Status:** pending

---

## Phase 5 — Dashboard wiring: sweep launch + convergence tab
**Files to create/modify:**
- `app/engine.py` (add `launch_sweep`, `poll_convergence`, `export_results` methods)
- `app/views/cases.py` (add "Launch Sweep" and "Export CSV" buttons)
- `tests/test_engine_unit.py` (create)

**What to implement:**
Wire `SweepGenerator`, `Submitter`, `ConvergenceMonitor`, and `ResultExporter` into `Engine` methods. Add "Launch Sweep" button in `CasesView` (opens a file picker for the YAML config, calls `engine.launch_sweep`). Add "Export CSV" button that calls `engine.export_results`. The convergence poll can be triggered manually from the dashboard rather than as a background thread (simpler, testable).

**Success test:** `tests/test_engine_unit.py::test_engine_get_all_cases_returns_list` — instantiate `Engine` with an in-memory DB (mock `SSHExecutor` and `OpenFOAMAdapter`), call `engine.get_all_cases()`, assert it returns a list (verifies the `get_all_cases` / `list_cases` fix from Phase 1 is exercised end-to-end through the Engine layer).

**Status:** pending
