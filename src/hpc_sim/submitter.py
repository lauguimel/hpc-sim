"""
HPC sweep submission pipeline.

:class:`Submitter` iterates GENERATED cases from the database, uploads them
via :class:`~hpc_sim.core.transfer.TransferManager`, writes a PBS / Slurm
script to the remote case directory, then calls
:meth:`~hpc_sim.core.pbs.PBSManager.submit_batch` and records the resulting
job IDs in the database.

All SSH / HPC calls are isolated in :meth:`Submitter.submit_sweep` so that
unit tests can mock that method without touching a real cluster.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Optional, TYPE_CHECKING

from .core.state import CaseState
from .jobscript import JobScriptGenerator, JobScriptConfig

if TYPE_CHECKING:
    from .core.config import HPCConfig
    from .core.db import CaseDatabase
    from .core.pbs import PBSManager
    from .core.transfer import TransferManager

logger = logging.getLogger(__name__)


class Submitter:
    """Orchestrate the upload + submit pipeline for a parameter sweep.

    Args:
        db:          :class:`~hpc_sim.core.db.CaseDatabase` instance.
        transfer:    :class:`~hpc_sim.core.transfer.TransferManager` instance.
        pbs:         :class:`~hpc_sim.core.pbs.PBSManager` instance.
        adapter:     Solver adapter (any :class:`~hpc_sim.solvers.base.SolverAdapter`).
        hpc_config:  :class:`~hpc_sim.core.config.HPCConfig`.
        job_config:  :class:`~hpc_sim.jobscript.JobScriptConfig` (scheduler params).
    """

    def __init__(
        self,
        db: CaseDatabase,
        transfer: TransferManager,
        pbs: PBSManager,
        adapter,
        hpc_config: HPCConfig,
        job_config: Optional[JobScriptConfig] = None,
    ) -> None:
        self.db = db
        self.transfer = transfer
        self.pbs = pbs
        self.adapter = adapter
        self.hpc_config = hpc_config
        self.job_config = job_config or JobScriptConfig()
        self._generator = JobScriptGenerator(adapter, self.job_config)

    # ------------------------------------------------------------------ #
    # Public API
    # ------------------------------------------------------------------ #

    def submit_sweep(
        self,
        *,
        group_name: Optional[str] = None,
        dry_run: bool = False,
    ) -> dict[str, Optional[str]]:
        """Upload and submit all GENERATED cases to the HPC.

        Steps per case:
          1. Upload local case dir via ``TransferManager.upload_case``.
          2. Render a PBS / Slurm script and write it to the remote dir via SSH.
          3. Collect all scripts into a batch dict.
          4. Call ``PBSManager.submit_batch`` once (single SSH session).
          5. Update database states to SUBMITTED and record job IDs.

        Args:
            group_name: Restrict to a specific sweep group (``None`` = all).
            dry_run:    Skip actual submission; log what would happen.

        Returns:
            Mapping ``case_id -> job_id`` (``None`` if submission failed).
        """
        cases = self.db.list_cases(group_name=group_name, state=CaseState.GENERATED)
        if not cases:
            logger.info("No GENERATED cases found — nothing to submit.")
            return {}

        remote_base = self.hpc_config.remote_base_dir
        local_base = self.hpc_config.local_path

        # ── Upload cases ─────────────────────────────────────────────────
        scripts: dict[str, str] = {}   # case_id -> remote script path

        for case in cases:
            case_id = case["case_id"]
            local_dir = Path(case.get("local_dir") or local_base / case_id)
            remote_dir = case.get("remote_dir") or f"{remote_base}/{case_id}"

            if dry_run:
                logger.info("[dry-run] Would upload %s -> %s", local_dir, remote_dir)
            else:
                ok = self.transfer.upload_case(local_dir, remote_parent=remote_base)
                if not ok:
                    logger.warning("Upload failed for %s — skipping.", case_id)
                    continue

            # Render the job script content
            script_content = self._generator.render(job_name=case_id)
            script_filename = "run.pbs" if self.job_config.scheduler == "pbs" else "run.sh"
            remote_script_path = f"{remote_dir}/{script_filename}"

            if dry_run:
                logger.info("[dry-run] Would write script to %s", remote_script_path)
            else:
                self._write_remote_script(remote_dir, script_filename, script_content)

            scripts[case_id] = remote_script_path

        if not scripts:
            return {}

        if dry_run:
            logger.info("[dry-run] Would submit %d scripts.", len(scripts))
            return {cid: None for cid in scripts}

        # ── Batch submit ─────────────────────────────────────────────────
        job_ids = self.pbs.submit_batch(scripts)

        # ── Update DB ────────────────────────────────────────────────────
        for case_id, job_id in job_ids.items():
            if job_id:
                self.db.update_state(
                    case_id,
                    CaseState.SUBMITTED,
                    job_id=job_id,
                )
                self.db.log_job(
                    case_id,
                    job_id,
                    mode="allrun",
                    ncpus=self.job_config.ncpus,
                )
                logger.info("Submitted %s -> job %s", case_id, job_id)
            else:
                logger.warning("Submission failed for %s.", case_id)

        return job_ids

    # ------------------------------------------------------------------ #
    # Helpers
    # ------------------------------------------------------------------ #

    def _write_remote_script(
        self, remote_dir: str, filename: str, content: str
    ) -> None:
        """Write *content* to ``remote_dir/filename`` via SSH."""
        # Escape single quotes in content
        safe_content = content.replace("'", "'\\''")
        self.transfer.ssh.run(
            f"mkdir -p {remote_dir} && "
            f"printf '%s' '{safe_content}' > {remote_dir}/{filename}"
        )
