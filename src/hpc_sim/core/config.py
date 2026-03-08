"""
HPC configuration — solver-agnostic.

Forked from hpc-foam v2.0.0, generalised to support any simulation solver
(OpenFOAM, Plume.jl, Nek5000, SU2, ...).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any, Optional


@dataclass
class SchedulerConfig:
    """PBS or Slurm scheduler defaults."""
    type: str = "pbs"           # "pbs" | "slurm"
    queue: str = "workq"        # PBS queue name or Slurm partition
    default_ncpus: int = 6
    default_mem: str = "8GB"
    default_walltime: str = "8:00:00"
    gpu: bool = False           # request a GPU node


@dataclass
class HPCConfig:
    """Configuration for an HPC environment and simulation runs.

    Solver-agnostic: the solver type is set on the SolverAdapter,
    not here. This class handles connection, paths, and scheduler only.
    """

    # -- Connection --
    hpc_host: str = "aqua.qut.edu.au"
    username: Optional[str] = None

    # -- Paths --
    remote_base_dir: str = "/data"
    local_base_dir: Optional[str] = None
    apptainer_wrapper: Optional[str] = None   # e.g. "OF9_RT.sh" or "plume.sif"

    # -- Scheduler --
    scheduler: SchedulerConfig = field(default_factory=SchedulerConfig)

    # -- Monitoring --
    check_interval: int = 300
    max_retries: int = 3

    # -- Database --
    db_path: Optional[str] = None

    # ------------------------------------------------------------------ #
    # Serialisation
    # ------------------------------------------------------------------ #

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def save(self, path: str | Path) -> None:
        Path(path).write_text(json.dumps(self.to_dict(), indent=2))

    @classmethod
    def load(cls, path: str | Path) -> HPCConfig:
        data = json.loads(Path(path).read_text())
        if "scheduler" in data and isinstance(data["scheduler"], dict):
            data["scheduler"] = SchedulerConfig(**data["scheduler"])
        return cls(**data)

    # ------------------------------------------------------------------ #
    # Convenience
    # ------------------------------------------------------------------ #

    @property
    def local_path(self) -> Path:
        return Path(self.local_base_dir) if self.local_base_dir else Path.cwd()

    @property
    def remote_path(self) -> Path:
        return Path(self.remote_base_dir)
