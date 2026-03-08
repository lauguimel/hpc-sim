"""
Base Protocol for solver adapters.

Each solver (OpenFOAM, Plume.jl, Nek5000, SU2...) implements SolverAdapter.
The rest of hpc-sim only talks to this interface.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional, Protocol, runtime_checkable


@dataclass
class SolverLog:
    """Parsed output from a solver run."""
    times: list[float] = field(default_factory=list)
    residuals: dict[str, list[float]] = field(default_factory=dict)  # field → [res@t0, ...]
    courant_max: list[float] = field(default_factory=list)
    converged: Optional[bool] = None
    clock_time_s: Optional[float] = None
    error_message: Optional[str] = None
    latest_time: Optional[float] = None


@dataclass
class CaseStatus:
    """Current state of a running/finished case."""
    latest_time: Optional[float] = None
    end_time: Optional[float] = None
    is_running: bool = False
    is_complete: bool = False
    walltime_killed: bool = False
    error: Optional[str] = None

    @property
    def progress(self) -> Optional[float]:
        if self.latest_time is not None and self.end_time:
            return min(self.latest_time / self.end_time, 1.0)
        return None


@runtime_checkable
class SolverAdapter(Protocol):
    """Protocol every solver adapter must implement.

    Attributes
    ----------
    name : str
        Human-readable solver name (e.g. "OpenFOAM", "Plume.jl").
    run_script : str
        Command to execute the simulation on the remote node.
    continue_script : str
        Command to continue a stopped simulation.
    clean_script : str
        Command to clean a case (remove time dirs, processor dirs...).
    """

    name: str
    run_script: str
    continue_script: str
    clean_script: str

    def parse_log(self, log_text: str) -> SolverLog:
        """Parse solver stdout/stderr into structured SolverLog."""
        ...

    def detect_status(self, ssh, remote_case_dir: str) -> CaseStatus:
        """Probe a remote case directory and return its current status."""
        ...

    def list_timesteps(self, ssh, remote_case_dir: str) -> list[float]:
        """Return available output timesteps on the remote (sorted ascending)."""
        ...

    def list_fields(self, ssh, remote_case_dir: str, time: float) -> list[str]:
        """Return field names available at a given timestep."""
        ...

    def vtk_path(self, local_case_dir: Path, time: float) -> Optional[Path]:
        """Return the local VTK file path for a given timestep (after download)."""
        ...
