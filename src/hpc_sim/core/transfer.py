"""
rsync-based file transfer between local machine and HPC.

Handles upload of OpenFOAM cases and download of results with sensible
exclude lists.
"""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import TYPE_CHECKING, Any, Optional

from .config import HPCConfig
from .ssh import SSHExecutor

if TYPE_CHECKING:
    from .db import CaseDatabase

# Files not needed on HPC
EXCLUDE_UPLOAD = [
    "processor*", "*.foam", "*.OpenFOAM", "postProcessing",
    "log.*", "dynamicCode", "*.o*", "*.e*", ".git", "__pycache__",
]

# Files not needed locally (too large or HPC-only)
EXCLUDE_DOWNLOAD = [
    "processor*", "*.foam", "*.OpenFOAM", "dynamicCode", ".git",
]


class TransferManager:
    """Upload and download OpenFOAM cases via rsync.

    Args:
        config: HPC configuration.

    Example::

        tm = TransferManager(config)
        tm.upload_case(Path("local/case1"))
        tm.download_case("case1", Path("local/results/case1"))
    """

    def __init__(
        self,
        config: HPCConfig,
        db: Optional[CaseDatabase] = None,
    ) -> None:
        self.config = config
        self.ssh = SSHExecutor.from_config(config)
        self.db = db

    def _rsync(
        self,
        src: str,
        dst: str,
        excludes: list[str],
        extra_flags: Optional[list[str]] = None,
        timeout: int = 300,
    ) -> subprocess.CompletedProcess:
        """Run rsync with ControlMaster transport."""
        cmd = [
            "rsync", "-avz", "--progress",
            "-e", self.ssh.rsync_transport,
        ]
        for ex in excludes:
            cmd += ["--exclude", ex]
        if extra_flags:
            cmd += extra_flags
        cmd += [src, dst]
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)

    # ------------------------------------------------------------------ #
    # Upload
    # ------------------------------------------------------------------ #

    def upload_case(
        self,
        local_case_dir: Path,
        remote_parent: Optional[str] = None,
        excludes: Optional[list[str]] = None,
        dry_run: bool = False,
    ) -> bool:
        """Upload a local OpenFOAM case to the HPC.

        Args:
            local_case_dir: Path to the local case directory.
            remote_parent: Remote parent directory (default: ``config.remote_base_dir``).
            excludes: Override the default exclude list.
            dry_run: If ``True``, use ``rsync --dry-run``.

        Returns:
            ``True`` on success.
        """
        remote_parent = remote_parent or self.config.remote_base_dir
        self.ssh.mkdir_p(f"{remote_parent}/{local_case_dir.name}")

        src = f"{local_case_dir}/"
        dst = f"{self.ssh.target}:{remote_parent}/{local_case_dir.name}/"
        extra = ["--dry-run"] if dry_run else None

        r = self._rsync(src, dst, excludes or EXCLUDE_UPLOAD, extra_flags=extra)
        success = r.returncode == 0
        if success and self.db and not dry_run:
            from .state import CaseState
            self.db.update_state(local_case_dir.name, CaseState.UPLOADED)
        return success

    def upload_cases(
        self,
        local_case_dirs: list[Path],
        remote_parent: Optional[str] = None,
        dry_run: bool = False,
    ) -> dict[str, bool]:
        """Upload multiple cases.

        Returns:
            Mapping ``case_name -> success``.
        """
        results = {}
        for d in local_case_dirs:
            results[d.name] = self.upload_case(d, remote_parent, dry_run=dry_run)
        return results

    # ------------------------------------------------------------------ #
    # Download
    # ------------------------------------------------------------------ #

    def download_case(
        self,
        case_name: str,
        local_dest: Path,
        remote_parent: Optional[str] = None,
        excludes: Optional[list[str]] = None,
    ) -> bool:
        """Download a case from HPC to local machine.

        Args:
            case_name: Case directory name on HPC.
            local_dest: Local destination directory.
            remote_parent: Remote parent (default: ``config.remote_base_dir``).
            excludes: Override default exclude list.

        Returns:
            ``True`` on success.
        """
        remote_parent = remote_parent or self.config.remote_base_dir
        local_dest.mkdir(parents=True, exist_ok=True)

        src = f"{self.ssh.target}:{remote_parent}/{case_name}/"
        dst = f"{local_dest}/"

        r = self._rsync(src, dst, excludes or EXCLUDE_DOWNLOAD)
        success = r.returncode == 0
        if success and self.db:
            from .state import CaseState
            self.db.update_state(case_name, CaseState.DOWNLOADED)
        return success

    def download_fields(
        self,
        case_name: str,
        local_dest: Path,
        fields: list[str],
        time: str | float = "latest",
        remote_parent: Optional[str] = None,
    ) -> bool:
        """Download specific field files from a case.

        Useful for selective download of U, p, tau, etc. without
        downloading the entire case.

        Args:
            case_name: Case directory name on HPC.
            local_dest: Local destination directory.
            fields: List of field names (e.g. ``["U", "p", "tau"]``).
            time: Time directory to download from (``"latest"`` queries HPC).
            remote_parent: Remote parent directory.

        Returns:
            ``True`` on success.
        """
        remote_parent = remote_parent or self.config.remote_base_dir
        remote_case = f"{remote_parent}/{case_name}"

        # Resolve "latest" time directory
        if time == "latest":
            times = self.ssh.ls_time_dirs(remote_case)
            if not times:
                return False
            time = times[-1]

        local_dest.mkdir(parents=True, exist_ok=True)

        cmd = [
            "rsync", "-avz",
            "-e", self.ssh.rsync_transport,
        ]
        # Include only specified fields in the target time dir
        cmd += [f"--include={time}/"]
        for f in fields:
            cmd += ["--include", f"{time}/{f}"]
        # Include mesh (constant/polyMesh) for context
        cmd += ["--include=constant/", "--include=constant/polyMesh/",
                "--include=constant/polyMesh/**"]
        cmd += ["--exclude=*"]
        cmd += [
            f"{self.ssh.target}:{remote_case}/",
            f"{local_dest}/",
        ]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
        return r.returncode == 0

    def download_logs(
        self,
        case_name: str,
        local_dest: Path,
        remote_parent: Optional[str] = None,
        log_patterns: Optional[list[str]] = None,
    ) -> bool:
        """Download only log files for a case.

        Args:
            case_name: Case directory name on HPC.
            local_dest: Local destination.
            remote_parent: Remote parent directory.
            log_patterns: Glob patterns to include (default: ``log.*``,
                ``*.o*``, ``*.e*``).

        Returns:
            ``True`` on success.
        """
        remote_parent = remote_parent or self.config.remote_base_dir
        local_dest.mkdir(parents=True, exist_ok=True)

        patterns = log_patterns or ["log.*", "*.o*", "*.e*"]
        cmd = [
            "rsync", "-avz",
            "-e", self.ssh.rsync_transport,
        ]
        # Include only log patterns
        cmd += ["--include=*/"]
        for p in patterns:
            cmd += ["--include", p]
        cmd += ["--exclude=*"]
        cmd += [
            f"{self.ssh.target}:{remote_parent}/{case_name}/",
            f"{local_dest}/",
        ]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        return r.returncode == 0
