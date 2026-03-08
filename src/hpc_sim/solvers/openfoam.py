"""
OpenFOAM solver adapter.

Ports the OpenFOAM-specific logic from hpc-foam v2.0.0 into the
solver-agnostic SolverAdapter interface.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional, TYPE_CHECKING

from hpc_sim.solvers.base import SolverAdapter, SolverLog, CaseStatus

if TYPE_CHECKING:
    from hpc_sim.core.ssh import SSHExecutor


# ── Error patterns ─────────────────────────────────────────────────────────

_ERROR_PATTERNS = [
    (re.compile(r"FOAM FATAL ERROR", re.IGNORECASE), "FOAM FATAL ERROR"),
    (re.compile(r"Floating point exception"), "Floating point exception"),
    (re.compile(r"Segmentation fault"), "Segmentation fault"),
    (re.compile(r"bad_alloc"), "Memory allocation failure"),
    (re.compile(r"PBS: job killed: walltime"), "PBS walltime exceeded"),
    (re.compile(r"DUE TO TIME LIMIT"), "Slurm walltime exceeded"),
]


# ── Adapter ─────────────────────────────────────────────────────────────────

@dataclass
class OpenFOAMAdapter:
    """SolverAdapter for OpenFOAM cases.

    Expects the standard OpenFOAM case layout:
        case/
          0/          ← initial conditions
          constant/   ← mesh, physical properties
          system/     ← controlDict, fvSchemes, fvSolution
          Allrun      ← run script
          Allcontinue ← continue script (optional)
          Allclean    ← clean script
          log.*       ← solver logs
    """

    name: str = "OpenFOAM"
    solver: str = "simpleFoam"          # e.g. simpleFoam, rheoFoam, interFoam
    parallel: bool = True
    apptainer_wrapper: Optional[str] = None   # e.g. "OF9_RT.sh"

    @property
    def run_script(self) -> str:
        if self.apptainer_wrapper:
            return f"bash Allrun {self.apptainer_wrapper}"
        return "bash Allrun"

    @property
    def continue_script(self) -> str:
        if self.apptainer_wrapper:
            return f"bash Allcontinue {self.apptainer_wrapper}"
        return "bash Allcontinue"

    @property
    def clean_script(self) -> str:
        return "bash Allclean"

    # ── Log parsing ──────────────────────────────────────────────────────

    def parse_log(self, log_text: str) -> SolverLog:
        """Parse an OpenFOAM solver log into SolverLog."""
        result = SolverLog()
        times: list[float] = []
        residuals: dict[str, list[float]] = {}
        courant_max: list[float] = []
        current_time: Optional[float] = None

        for line in log_text.splitlines():
            # Time step header
            tm = re.match(r"^Time = ([\d.eE+-]+)", line)
            if tm:
                current_time = float(tm.group(1))
                times.append(current_time)
                continue

            if current_time is None:
                self._check_errors(line, result)
                continue

            # Residuals
            rm = re.search(
                r"Solving for (\w+),.*Initial residual = ([\d.eE+-]+)", line
            )
            if rm:
                fname, val = rm.group(1), float(rm.group(2))
                residuals.setdefault(fname, []).append(val)

            # Courant number
            cm = re.search(r"Courant Number.*max:\s*([\d.eE+-]+)", line)
            if cm:
                courant_max.append(float(cm.group(1)))

            # Completion
            if re.match(r"^End$", line.strip()):
                result.converged = True

            self._check_errors(line, result)

        result.times = times
        result.residuals = residuals
        result.courant_max = courant_max
        result.latest_time = times[-1] if times else None
        return result

    def _check_errors(self, line: str, result: SolverLog) -> None:
        for pattern, msg in _ERROR_PATTERNS:
            if pattern.search(line):
                result.error_message = msg
                if "walltime" in msg.lower() or "time limit" in msg.lower():
                    result.converged = False

    # ── Remote probing ───────────────────────────────────────────────────

    def detect_status(self, ssh: SSHExecutor, remote_case_dir: str) -> CaseStatus:
        """Probe remote case directory for current simulation status."""
        status = CaseStatus()

        # Check if directory exists
        if not ssh.file_exists(remote_case_dir):
            status.error = "Remote case directory not found"
            return status

        # List time directories
        times = self.list_timesteps(ssh, remote_case_dir)
        if times:
            status.latest_time = times[-1]

        # Get end time from controlDict
        r = ssh.run(
            f"grep -m1 'endTime' {remote_case_dir}/system/controlDict "
            f"| awk '{{print $2}}' | tr -d ';'"
        )
        if r.returncode == 0 and r.stdout.strip():
            try:
                status.end_time = float(r.stdout.strip())
            except ValueError:
                pass

        # Check if solver is currently running (lock file or processor dirs)
        r_proc = ssh.run(f"ls -d {remote_case_dir}/processor0 2>/dev/null")
        has_parallel = r_proc.returncode == 0

        # Check for walltime kill signature in latest log
        r_log = ssh.run(
            f"tail -5 {remote_case_dir}/log.* 2>/dev/null | grep -i 'walltime\\|TIME LIMIT'"
        )
        if r_log.returncode == 0 and r_log.stdout.strip():
            status.walltime_killed = True

        # Determine completion
        if status.latest_time is not None and status.end_time is not None:
            status.is_complete = status.latest_time >= status.end_time * 0.999

        return status

    def list_timesteps(self, ssh: SSHExecutor, remote_case_dir: str) -> list[float]:
        """List numeric time directories on the remote."""
        # Handle both serial and parallel (processor0) layouts
        r = ssh.run(
            f"ls -d {remote_case_dir}/[0-9]* 2>/dev/null "
            f"| xargs -I{{}} basename {{}} | sort -n"
        )
        if r.returncode != 0 or not r.stdout.strip():
            # Try processor0 for parallel cases
            r = ssh.run(
                f"ls -d {remote_case_dir}/processor0/[0-9]* 2>/dev/null "
                f"| xargs -I{{}} basename {{}} | sort -n"
            )
        if r.returncode != 0 or not r.stdout.strip():
            return []
        result = []
        for s in r.stdout.strip().splitlines():
            try:
                result.append(float(s))
            except ValueError:
                pass
        return result

    def list_fields(
        self, ssh: SSHExecutor, remote_case_dir: str, time: float
    ) -> list[str]:
        """List field files available at a given timestep."""
        time_str = self._fmt_time(time)
        r = ssh.run(f"ls {remote_case_dir}/{time_str}/ 2>/dev/null")
        if r.returncode != 0:
            return []
        return [
            f for f in r.stdout.strip().splitlines()
            if not f.startswith("uniform") and "." not in f
        ]

    def vtk_path(self, local_case_dir: Path, time: float) -> Optional[Path]:
        """Return path to converted VTK file, or None if not converted yet."""
        # OpenFOAM VTK export goes to VTK/ or postProcessing/
        vtk_dir = local_case_dir / "VTK"
        time_str = self._fmt_time(time)
        candidates = list(vtk_dir.glob(f"*_{time_str}.vtk")) if vtk_dir.exists() else []
        return candidates[0] if candidates else None

    @staticmethod
    def _fmt_time(t: float) -> str:
        """Format a timestep float as OpenFOAM directory name."""
        if t == int(t):
            return str(int(t))
        return str(t)
