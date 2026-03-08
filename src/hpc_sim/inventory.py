"""
Case inventory — compare local vs remote file state.

Answers the question: "what do I have locally, what is on the HPC,
and what do I need to download?"
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional, TYPE_CHECKING

if TYPE_CHECKING:
    from hpc_sim.core.ssh import SSHExecutor
    from hpc_sim.solvers.base import SolverAdapter


@dataclass
class FileEntry:
    """Status of a single file or directory across local and remote."""
    rel_path: str               # relative to case root
    local: bool = False         # exists locally
    remote: bool = False        # exists on HPC
    local_size: int = 0         # bytes, 0 if absent
    remote_size: int = 0        # bytes, 0 if absent
    is_dir: bool = False

    @property
    def status(self) -> str:
        if self.local and self.remote:
            return "synced"
        if self.local and not self.remote:
            return "local_only"
        if self.remote and not self.local:
            return "remote_only"
        return "missing"

    @property
    def status_icon(self) -> str:
        icons = {
            "synced": "✅",
            "local_only": "💻",
            "remote_only": "☁️",
            "missing": "❌",
        }
        return icons[self.status]


@dataclass
class TimestepInventory:
    """Inventory of a single output timestep."""
    time: float
    local: bool = False
    remote: bool = False
    fields_local: list[str] = field(default_factory=list)
    fields_remote: list[str] = field(default_factory=list)

    @property
    def fields_missing_locally(self) -> list[str]:
        return [f for f in self.fields_remote if f not in self.fields_local]


@dataclass
class CaseInventory:
    """Full inventory of a simulation case (local vs remote)."""
    case_id: str
    local_dir: Optional[Path]
    remote_dir: str
    files: list[FileEntry] = field(default_factory=list)
    timesteps: list[TimestepInventory] = field(default_factory=list)

    @property
    def remote_only_timesteps(self) -> list[TimestepInventory]:
        return [t for t in self.timesteps if t.remote and not t.local]

    @property
    def synced_timesteps(self) -> list[TimestepInventory]:
        return [t for t in self.timesteps if t.local and t.remote]

    @property
    def latest_remote_time(self) -> Optional[float]:
        remote = [t.time for t in self.timesteps if t.remote]
        return max(remote) if remote else None

    @property
    def latest_local_time(self) -> Optional[float]:
        local = [t.time for t in self.timesteps if t.local]
        return max(local) if local else None

    def summary(self) -> str:
        n_remote = sum(1 for t in self.timesteps if t.remote)
        n_local = sum(1 for t in self.timesteps if t.local)
        return (
            f"Case {self.case_id}: "
            f"{n_remote} timesteps remote, {n_local} local. "
            f"Latest remote: {self.latest_remote_time}, "
            f"Latest local: {self.latest_local_time}"
        )


class CaseInventoryBuilder:
    """Build a CaseInventory by comparing local dir with remote HPC dir."""

    def __init__(self, ssh: SSHExecutor, solver: SolverAdapter):
        self.ssh = ssh
        self.solver = solver

    def build(
        self,
        case_id: str,
        local_dir: Optional[Path],
        remote_dir: str,
        include_fields: bool = True,
    ) -> CaseInventory:
        inv = CaseInventory(
            case_id=case_id,
            local_dir=local_dir,
            remote_dir=remote_dir,
        )

        # ── Timestep inventory ────────────────────────────────────────────
        remote_times = set(self.solver.list_timesteps(self.ssh, remote_dir))
        local_times = set(self._list_local_times(local_dir)) if local_dir else set()

        all_times = sorted(remote_times | local_times)
        for t in all_times:
            entry = TimestepInventory(
                time=t,
                local=t in local_times,
                remote=t in remote_times,
            )
            if include_fields and t in remote_times:
                entry.fields_remote = self.solver.list_fields(self.ssh, remote_dir, t)
            if include_fields and t in local_times and local_dir:
                entry.fields_local = self._list_local_fields(local_dir, t)
            inv.timesteps.append(entry)

        # ── Static directory inventory ────────────────────────────────────
        for rel in ["constant/polyMesh", "system", "0"]:
            local_exists = (local_dir / rel).exists() if local_dir else False
            remote_exists = self._remote_exists(f"{remote_dir}/{rel}")
            inv.files.append(FileEntry(
                rel_path=rel,
                local=local_exists,
                remote=remote_exists,
                is_dir=True,
            ))

        return inv

    # ── Internal helpers ─────────────────────────────────────────────────

    def _list_local_times(self, local_dir: Path) -> list[float]:
        if not local_dir or not local_dir.exists():
            return []
        result = []
        for p in local_dir.iterdir():
            if p.is_dir():
                try:
                    result.append(float(p.name))
                except ValueError:
                    pass
        return sorted(result)

    def _list_local_fields(self, local_dir: Path, time: float) -> list[str]:
        fmt = OpenFOAMAdapter._fmt_time(time)
        time_dir = local_dir / fmt
        if not time_dir.exists():
            return []
        return [
            f.name for f in time_dir.iterdir()
            if f.is_file() and not f.name.startswith(".")
        ]

    def _remote_exists(self, path: str) -> bool:
        return self.ssh.file_exists(path)


# Local import to avoid circular dependency
from hpc_sim.solvers.openfoam import OpenFOAMAdapter  # noqa: E402
