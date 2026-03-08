# CLAUDE.md — hpc-sim

## Project Overview

Solver-agnostic HPC simulation manager with remote mesh/result viewer.
Forked from hpc-foam v2.0.0 — generalised to support any CFD solver (OpenFOAM, Plume.jl, ...).

Core features: SSH + PBS/Slurm job submission, lazy fetch of remote results, local/remote inventory, Trame 3D browser viewer, solver adapters.

## Project Structure

```
src/hpc_sim/
  core/
    ssh.py         # Paramiko SSH connection pool
    pbs.py         # PBS/Slurm job submission & monitoring
    state.py       # Job state machine
    db.py          # SQLite case database
    transfer.py    # rsync-based file transfer
    monitor.py     # Polling / auto-continue on walltime
    config.py      # Config loading (JSON/YAML)
  solvers/
    base.py        # Abstract solver adapter interface
    openfoam.py    # OpenFOAM adapter (foamlib)
  inventory.py     # Local vs remote file comparison
  lazy_fetch.py    # On-demand timestep/field download with cache
app/
  main.py          # Trame dashboard entry point
  engine.py        # Shared application state
  views/
    cases.py       # Case list table
    viewer.py      # 3D VTK viewer (PyVista + Trame)
    files.py       # File inventory + selective download
pyproject.toml     # Package definition & dependencies
```

## Environment

```bash
conda activate hpc-sim
pip install -e ".[viewer,foam,dev]"
```

## Key Commands

```bash
# Start the dashboard
python app/main.py --config config.json --db cases.db --port 8080

# Run tests
conda run -n hpc-sim pytest

# Install / update deps
pip install -e ".[viewer,foam,dev]"

# Install package only (no extras)
pip install -e .
```

## Technical Decisions

- **Scheduler**: PBS (primary), Slurm (planned) — abstracted via `core/pbs.py`
- **SSH**: Paramiko connection pool in `core/ssh.py`
- **State machine**: job lifecycle in `core/state.py` (PENDING → RUNNING → DONE / FAILED)
- **Storage**: SQLite via `core/db.py` — no external DB dependency
- **Viewer**: Trame + PyVista + VTK — browser-only, no ParaView install required
- **Solver abstraction**: `solvers/base.py` defines the interface; add a new adapter to support a new solver
- **Target HPC**: aqua.qut.edu.au (PBS queue `workq`)

## Adding a New Solver Adapter

1. Create `src/hpc_sim/solvers/<name>.py`
2. Subclass `solvers.base.SolverAdapter`
3. Implement: `prepare_case()`, `run_command()`, `parse_residuals()`, `list_timesteps()`
4. Register in `solvers/__init__.py`

## Out of Scope

- Do not modify `core/` without reviewing the state machine implications
- Do not delete `cases.db` (runtime state) — it is gitignored
- Do not commit `config.json` — it contains credentials (gitignored)
- Raw simulation data on remote HPC is never committed

## Language

- Communication: French
- Code, commits, comments, docs: English
