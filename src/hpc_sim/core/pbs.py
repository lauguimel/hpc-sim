"""
PBS job submission and monitoring.

Handles ``qsub``, ``qstat``, ``qdel`` via :class:`SSHExecutor`, with support
for batch submission through a single SSH session.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Any, Optional

from .ssh import SSHExecutor


class JobState(Enum):
    """PBS job states."""
    QUEUED = "Q"
    RUNNING = "R"
    HELD = "H"
    WAITING = "W"
    EXITING = "E"
    FINISHED = "F"
    UNKNOWN = "U"

    @classmethod
    def from_char(cls, char: str) -> JobState:
        """Convert a single-character PBS state to enum."""
        for member in cls:
            if member.value == char:
                return member
        return cls.UNKNOWN


@dataclass
class PBSJob:
    """Represents a single PBS job.

    Attributes:
        job_id: Full PBS job id (e.g. ``"12345.aqua"``).
        name: Human-readable name (usually the case directory name).
        script_path: Path to the PBS script on the HPC.
        state: Current job state.
        submit_time: When the job was submitted.
        exit_code: Exit code (``None`` while running).
    """

    job_id: Optional[str] = None
    name: Optional[str] = None
    script_path: Optional[Path] = None
    state: JobState = JobState.UNKNOWN
    submit_time: Optional[datetime] = None
    exit_code: Optional[int] = None
    resources_used: dict[str, Any] = field(default_factory=dict)

    @property
    def is_active(self) -> bool:
        """``True`` if the job is queued, running, or waiting."""
        return self.state in (JobState.QUEUED, JobState.RUNNING, JobState.WAITING)

    @property
    def is_finished(self) -> bool:
        return self.state == JobState.FINISHED

    @property
    def short_id(self) -> str:
        """Numeric part of the job id (e.g. ``"12345"``)."""
        return self.job_id.split(".")[0] if self.job_id else ""


class PBSManager:
    """Manage PBS jobs via SSH.

    Args:
        ssh: An :class:`SSHExecutor` instance.

    Example::

        ssh = SSHExecutor.from_config(config)
        pbs = PBSManager(ssh)
        job = pbs.submit(Path("/home/user/case/run.pbs"), name="mycase")
        pbs.update(job)
        print(job.state)
    """

    def __init__(self, ssh: SSHExecutor) -> None:
        self.ssh = ssh
        self._jobs: dict[str, PBSJob] = {}

    # ------------------------------------------------------------------ #
    # Single-job operations
    # ------------------------------------------------------------------ #

    def submit(
        self,
        script_path: Path | str,
        name: Optional[str] = None,
        dependencies: Optional[list[str]] = None,
    ) -> PBSJob:
        """Submit a PBS script.

        Args:
            script_path: Absolute path to the ``.pbs`` file on the HPC.
            name: Optional ``-N`` override.
            dependencies: Job IDs this job depends on (``afterok``).

        Returns:
            A :class:`PBSJob` with state ``QUEUED``.

        Raises:
            RuntimeError: If ``qsub`` fails.
        """
        cmd = "qsub"
        if name:
            cmd += f" -N {name}"
        if dependencies:
            cmd += f" -W depend=afterok:{':'.join(dependencies)}"
        cmd += f" {script_path}"

        r = self.ssh.run(cmd, timeout=30)
        if r.returncode != 0:
            raise RuntimeError(f"qsub failed: {r.stderr.strip()}")

        job = PBSJob(
            job_id=r.stdout.strip(),
            name=name,
            script_path=Path(script_path),
            state=JobState.QUEUED,
            submit_time=datetime.now(),
        )
        self._jobs[job.job_id] = job
        return job

    def update(self, job: PBSJob) -> PBSJob:
        """Refresh job state from ``qstat -fx``.

        Modifies *job* in place and returns it.
        """
        r = self.ssh.run(f"qstat -fx {job.job_id}", timeout=30)
        if r.returncode != 0:
            job.state = JobState.UNKNOWN
            return job

        out = r.stdout

        m = re.search(r"job_state = (\w)", out)
        if m:
            job.state = JobState.from_char(m.group(1))

        m = re.search(r"Exit_status = (\d+)", out)
        if m:
            job.exit_code = int(m.group(1))

        for m in re.finditer(r"resources_used\.(\w+) = (.+)", out):
            job.resources_used[m.group(1)] = m.group(2).strip()

        return job

    def kill(self, job_id: str, force: bool = False) -> bool:
        """Kill a PBS job (``qdel``)."""
        cmd = f"qdel -W force {job_id}" if force else f"qdel {job_id}"
        return self.ssh.run(cmd, timeout=15).returncode == 0

    # ------------------------------------------------------------------ #
    # Queue introspection
    # ------------------------------------------------------------------ #

    def queue_status(self, username: Optional[str] = None) -> list[PBSJob]:
        """Return a list of jobs from ``qstat``."""
        cmd = f"qstat -u {username}" if username else "qstat"
        r = self.ssh.run(cmd, timeout=30)
        if r.returncode != 0:
            return []

        jobs: list[PBSJob] = []
        for line in r.stdout.strip().splitlines()[2:]:  # skip header
            parts = line.split()
            if len(parts) >= 5:
                jobs.append(PBSJob(
                    job_id=parts[0],
                    name=parts[1],
                    state=JobState.from_char(parts[4]),
                ))
        return jobs

    # ------------------------------------------------------------------ #
    # Batch submission (single SSH session)
    # ------------------------------------------------------------------ #

    def submit_batch(
        self,
        scripts: dict[str, Path | str],
        delay_s: float = 0.1,
    ) -> dict[str, Optional[str]]:
        """Submit multiple PBS scripts in one SSH session.

        Args:
            scripts: Mapping ``case_name -> script_path`` (remote paths).
            delay_s: Delay between submissions in seconds.

        Returns:
            Mapping ``case_name -> job_id`` (``None`` on failure).
        """
        lines = ["set +e"]
        for case_name, script_path in scripts.items():
            script_dir = str(Path(script_path).parent)
            script_file = Path(script_path).name
            lines.append(
                f'cd {script_dir} && '
                f'JOB=$(qsub -N {case_name} {script_file} 2>&1) && '
                f'echo "OK:{case_name}:$JOB" || '
                f'echo "FAIL:{case_name}:$JOB"; '
                f'sleep {delay_s}'
            )

        timeout = max(120, len(scripts) * 5 + 60)
        r = self.ssh.run_script("\n".join(lines), timeout=timeout)

        results: dict[str, Optional[str]] = {n: None for n in scripts}
        for line in r.stdout.splitlines():
            if line.startswith("OK:"):
                _, name, jid = line.split(":", 2)
                results[name] = jid.strip()
                self._jobs[jid.strip()] = PBSJob(
                    job_id=jid.strip(), name=name,
                    state=JobState.QUEUED, submit_time=datetime.now(),
                )
            elif line.startswith("FAIL:"):
                _, name, msg = line.split(":", 2)
                results[name] = None

        return results


# ============================================================
# Slurm support
# ============================================================

_SLURM_STATE_MAP: dict[str, JobState] = {
    "PENDING": JobState.QUEUED,
    "RUNNING": JobState.RUNNING,
    "COMPLETED": JobState.FINISHED,
    "FAILED": JobState.UNKNOWN,      # reuse UNKNOWN as "terminal failure"
    "CANCELLED": JobState.UNKNOWN,
    "TIMEOUT": JobState.FINISHED,
}

# Public mapping used by tests / external code
SLURM_DONE = JobState.FINISHED
SLURM_FAILED = JobState.UNKNOWN


def _map_slurm_state(raw: str) -> JobState:
    """Map a Slurm state string to :class:`JobState`."""
    return _SLURM_STATE_MAP.get(raw.upper(), JobState.UNKNOWN)


class SlurmManager:
    """Manage Slurm jobs via SSH.

    Mirrors the :class:`PBSManager` interface so callers can swap schedulers
    transparently.

    Args:
        ssh: An :class:`SSHExecutor` instance.

    Example::

        ssh = SSHExecutor.from_config(config)
        slurm = SlurmManager(ssh)
        job_id = slurm.submit("/home/user/case/run.sh")
        print(slurm.status(job_id))
    """

    def __init__(self, ssh: SSHExecutor) -> None:
        self.ssh = ssh

    # ------------------------------------------------------------------ #
    # Single-job operations
    # ------------------------------------------------------------------ #

    def submit(self, script_path: str) -> str:
        """Submit a Slurm script with ``sbatch``.

        Args:
            script_path: Absolute path to the ``.sh`` file on the HPC.

        Returns:
            The Slurm job ID string (e.g. ``"987654"``).

        Raises:
            RuntimeError: If ``sbatch`` fails.
        """
        r = self.ssh.run(f"sbatch {script_path}", timeout=30)
        if r.returncode != 0:
            raise RuntimeError(f"sbatch failed: {r.stderr.strip()}")
        # sbatch prints: "Submitted batch job 987654"
        return r.stdout.strip().split()[-1]

    def status(self, job_id: str) -> JobState:
        """Query job state via ``squeue``.

        Falls back to ``sacct`` if the job is no longer in the queue.

        Args:
            job_id: Slurm job ID.

        Returns:
            The current :class:`JobState`.
        """
        r = self.ssh.run(f"squeue -j {job_id} -h -o %T", timeout=30)
        if r.returncode == 0 and r.stdout.strip():
            return _map_slurm_state(r.stdout.strip())

        # Job not in queue — query accounting
        r2 = self.ssh.run(
            f"sacct -j {job_id} --noheader -o State --parsable2", timeout=30
        )
        if r2.returncode == 0 and r2.stdout.strip():
            raw = r2.stdout.strip().splitlines()[0].split("|")[0]
            return _map_slurm_state(raw)

        return JobState.UNKNOWN

    def kill(self, job_id: str) -> None:
        """Cancel a Slurm job with ``scancel``.

        Args:
            job_id: Slurm job ID.
        """
        self.ssh.run(f"scancel {job_id}", timeout=15)

    # ------------------------------------------------------------------ #
    # Batch submission
    # ------------------------------------------------------------------ #

    def submit_batch(self, script_paths: list) -> list[str]:
        """Submit multiple scripts and return their job IDs.

        Args:
            script_paths: List of absolute remote paths to ``.sh`` files.

        Returns:
            List of job ID strings (empty string on failure for that entry).
        """
        job_ids: list[str] = []
        for path in script_paths:
            try:
                job_ids.append(self.submit(path))
            except RuntimeError:
                job_ids.append("")
        return job_ids
