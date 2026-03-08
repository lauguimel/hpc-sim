# hpc-sim

Solver-agnostic HPC simulation manager with remote mesh/result viewer.

Forked from [hpc-foam](../hpc-foam) v2.0.0 — generalised to support any CFD solver (OpenFOAM, Plume.jl, ...).

## Features

- **SSH + PBS/Slurm** job management (submit, monitor, auto-continue on walltime)
- **Lazy fetch** — download only the timesteps/fields you need, cached locally
- **Local vs remote inventory** — see what's where at a glance
- **Trame 3D viewer** — browse mesh and results in the browser (no ParaView install)
- **Solver-agnostic** — swap OpenFOAM for Plume.jl by changing one adapter

## Install

```bash
pip install -e ".[viewer,foam]"
```

## Usage

```bash
# Start the dashboard
python app/main.py --config config.json --db cases.db --port 8080
```

## Config example

```json
{
  "hpc_host": "aqua.qut.edu.au",
  "username": "your_username",
  "remote_base_dir": "/scratch/your_username/simulations",
  "local_base_dir": "/Users/you/simulations",
  "apptainer_wrapper": "OF9_RT.sh",
  "scheduler": {
    "type": "pbs",
    "queue": "workq",
    "default_ncpus": 6,
    "default_mem": "8GB",
    "default_walltime": "8:00:00"
  }
}
```

## Structure

```
src/hpc_sim/
  core/          # SSH, PBS/Slurm, state machine, SQLite DB, rsync (from hpc-foam)
  solvers/       # Solver adapters: OpenFOAM, Plume.jl (coming)
  inventory.py   # Local vs remote file comparison
  lazy_fetch.py  # On-demand timestep/field download with cache
app/
  main.py        # Trame dashboard entry point
  engine.py      # Shared application state
  views/
    cases.py     # Case list table
    viewer.py    # 3D VTK viewer
    files.py     # File inventory + selective download
```
