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

import yaml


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
        """Load from JSON or YAML (structured or flat)."""
        p = Path(path)
        raw = yaml.safe_load(p.read_text()) if p.suffix in (".yaml", ".yml") else json.loads(p.read_text())

        if p.suffix in (".yaml", ".yml"):
            raw = cls._from_yaml_dict(raw)

        if "scheduler" in raw and isinstance(raw["scheduler"], dict):
            raw["scheduler"] = SchedulerConfig(**raw["scheduler"])
        return cls(**raw)

    @staticmethod
    def _from_yaml_dict(d: dict) -> dict:
        """Map the structured YAML format to flat HPCConfig fields."""
        flat: dict[str, Any] = {}
        conn = d.get("connection", {})
        flat["hpc_host"] = conn.get("hpc_host", "aqua.qut.edu.au")
        flat["username"] = conn.get("username")
        flat["remote_base_dir"] = conn.get("remote_base_dir", "/scratch")

        ctr = d.get("container", {})
        flat["apptainer_wrapper"] = ctr.get("apptainer_wrapper")

        res = d.get("resources", {})
        local = d.get("local", {})
        flat["local_base_dir"] = str(Path(local["local_base_dir"]).expanduser()) if local.get("local_base_dir") else None
        flat["scheduler"] = SchedulerConfig(
            type=res.get("scheduler", "pbs"),
            queue=res.get("queue", "workq"),
            default_ncpus=res.get("default_ncpus", 6),
            default_mem=res.get("default_mem", "8GB"),
            default_walltime=res.get("default_walltime", "8:00:00"),
            gpu=res.get("gpu", False),
        )

        mon = d.get("monitoring", {})
        flat["check_interval"] = mon.get("check_interval", 300)
        flat["max_retries"] = mon.get("max_retries", 3)
        return flat

    # ------------------------------------------------------------------ #
    # Convenience
    # ------------------------------------------------------------------ #

    @property
    def local_path(self) -> Path:
        return Path(self.local_base_dir) if self.local_base_dir else Path.cwd()

    @property
    def remote_path(self) -> Path:
        return Path(self.remote_base_dir)
