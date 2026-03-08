"""
Lazy fetcher — download only what you need, cache locally.

Instead of rsyncing an entire case (can be GB), LazyFetcher downloads
individual timesteps or fields on demand and caches them.
"""

from __future__ import annotations

import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional, TYPE_CHECKING

if TYPE_CHECKING:
    from hpc_sim.core.ssh import SSHExecutor
    from hpc_sim.core.config import HPCConfig
    from hpc_sim.solvers.base import SolverAdapter


@dataclass
class FetchResult:
    ok: bool
    local_path: Optional[Path] = None
    error: Optional[str] = None
    bytes_transferred: int = 0


class LazyFetcher:
    """Download individual timesteps and fields on demand.

    Files are cached under ``cache_root / case_id / <timestep> / <field>``.
    A second call for the same (case, timestep, fields) returns the cache
    immediately without any SSH/rsync.

    Parameters
    ----------
    ssh:
        SSHExecutor connected to the HPC.
    solver:
        SolverAdapter (knows how to list timesteps and fields).
    config:
        HPCConfig (paths, host).
    cache_root:
        Local directory for cached downloads (default: ~/.hpc-sim/cache).
    """

    def __init__(
        self,
        ssh: SSHExecutor,
        solver: SolverAdapter,
        config: HPCConfig,
        cache_root: Optional[Path] = None,
    ):
        self.ssh = ssh
        self.solver = solver
        self.config = config
        self.cache_root = cache_root or Path.home() / ".hpc-sim" / "cache"
        self.cache_root.mkdir(parents=True, exist_ok=True)

    # ── Public API ───────────────────────────────────────────────────────

    def list_remote_times(self, case_id: str) -> list[float]:
        """Return available timesteps on the HPC (fast SSH ls)."""
        remote_dir = self._remote_dir(case_id)
        return self.solver.list_timesteps(self.ssh, remote_dir)

    def list_remote_fields(self, case_id: str, time: float) -> list[str]:
        """Return field names available at a given timestep on the HPC."""
        remote_dir = self._remote_dir(case_id)
        return self.solver.list_fields(self.ssh, remote_dir, time)

    def fetch_timestep(
        self,
        case_id: str,
        time: float,
        fields: Optional[list[str]] = None,
        force: bool = False,
    ) -> FetchResult:
        """Download a single timestep (and optionally specific fields).

        Also downloads ``constant/polyMesh`` if not already cached
        (needed to build the mesh for visualisation).

        Parameters
        ----------
        case_id:
            Case identifier (maps to remote_base_dir/case_id).
        time:
            Simulation time to fetch.
        fields:
            Field names to download. None = all fields at this timestep.
        force:
            Re-download even if already cached.
        """
        local_case = self._local_case_dir(case_id)
        time_str = self._fmt_time(time)
        local_time_dir = local_case / time_str

        # Check cache
        if not force and local_time_dir.exists():
            if fields is None or all((local_time_dir / f).exists() for f in fields):
                return FetchResult(ok=True, local_path=local_case)

        local_case.mkdir(parents=True, exist_ok=True)

        # Always fetch mesh if missing
        if not (local_case / "constant" / "polyMesh").exists():
            r = self._rsync_path(case_id, "constant/polyMesh", local_case)
            if not r.ok:
                return r

        # Fetch the timestep
        if fields is None:
            # Download entire timestep directory
            r = self._rsync_path(case_id, time_str, local_case)
        else:
            # Download only requested fields
            local_time_dir.mkdir(parents=True, exist_ok=True)
            for f in fields:
                r = self._rsync_path(case_id, f"{time_str}/{f}", local_case)
                if not r.ok:
                    return r

        return FetchResult(ok=True, local_path=local_case)

    def fetch_logs(self, case_id: str) -> FetchResult:
        """Download solver logs only (fast, for convergence monitoring)."""
        local_case = self._local_case_dir(case_id)
        local_case.mkdir(parents=True, exist_ok=True)
        remote_dir = self._remote_dir(case_id)

        cmd = self._rsync_cmd(
            src=f"{self.ssh.target}:{remote_dir}/",
            dst=str(local_case) + "/",
            includes=["log.*", "*.o*", "*.e*"],
            excludes=["*"],
        )
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode != 0:
            return FetchResult(ok=False, error=r.stderr)
        return FetchResult(ok=True, local_path=local_case)

    def fetch_mesh_only(self, case_id: str) -> FetchResult:
        """Download constant/polyMesh (for mesh preview without results)."""
        local_case = self._local_case_dir(case_id)
        local_case.mkdir(parents=True, exist_ok=True)
        return self._rsync_path(case_id, "constant", local_case)

    def local_path(self, case_id: str) -> Path:
        """Return the local cache directory for a case."""
        return self._local_case_dir(case_id)

    def is_cached(self, case_id: str, time: float, fields: Optional[list[str]] = None) -> bool:
        """Check if a timestep is already in local cache."""
        time_dir = self._local_case_dir(case_id) / self._fmt_time(time)
        if not time_dir.exists():
            return False
        if fields is None:
            return True
        return all((time_dir / f).exists() for f in fields)

    # ── Internal ─────────────────────────────────────────────────────────

    def _remote_dir(self, case_id: str) -> str:
        return f"{self.config.remote_base_dir}/{case_id}"

    def _local_case_dir(self, case_id: str) -> Path:
        return self.cache_root / case_id

    def _rsync_path(self, case_id: str, rel_path: str, local_dest: Path) -> FetchResult:
        """Rsync a single relative path from the remote case."""
        remote_dir = self._remote_dir(case_id)
        cmd = [
            "rsync", "-avz", "--relative",
            "-e", self.ssh.rsync_transport,
            f"{self.ssh.target}:{remote_dir}/./{rel_path}",
            str(local_dest) + "/",
        ]
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode != 0:
            return FetchResult(ok=False, error=r.stderr.strip())
        return FetchResult(ok=True, local_path=local_dest / rel_path)

    def _rsync_cmd(
        self,
        src: str,
        dst: str,
        includes: list[str],
        excludes: list[str],
    ) -> list[str]:
        cmd = ["rsync", "-avz", "-e", self.ssh.rsync_transport]
        for inc in includes:
            cmd += ["--include", inc]
        for exc in excludes:
            cmd += ["--exclude", exc]
        cmd += [src, dst]
        return cmd

    @staticmethod
    def _fmt_time(t: float) -> str:
        if t == int(t):
            return str(int(t))
        return str(t)
