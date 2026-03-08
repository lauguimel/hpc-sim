"""
Unit tests for SlurmManager + Engine.get_scheduler().

No SSH, no HPC — pure Python.
"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from hpc_sim.core.pbs import SlurmManager, PBSManager
from hpc_sim.jobscript import JobScriptGenerator, JobScriptConfig
from hpc_sim.solvers.openfoam import OpenFOAMAdapter


# ── helpers ───────────────────────────────────────────────────────────────────

def _make_engine(tmp_path: Path, scheduler_type: str = "pbs"):
    """Construct an Engine with mocked SSH and the given scheduler type."""
    from hpc_sim.core.config import HPCConfig, SchedulerConfig
    from app.engine import Engine

    cfg = HPCConfig(
        hpc_host="localhost",
        username="test",
        remote_base_dir="/tmp/remote",
        local_base_dir=str(tmp_path),
        scheduler=SchedulerConfig(type=scheduler_type),
    )
    db_path = tmp_path / "test.db"

    with (
        patch("app.engine.SSHExecutor", return_value=MagicMock()),
        patch("app.engine.OpenFOAMAdapter", return_value=MagicMock()),
        patch("app.engine.LazyFetcher", return_value=MagicMock()),
        patch("app.engine.CaseInventoryBuilder", return_value=MagicMock()),
    ):
        engine = Engine(config=cfg, db_path=db_path)
    return engine


# ── tests ─────────────────────────────────────────────────────────────────────

def test_slurm_manager_imports():
    """SlurmManager can be imported and instantiated without SSH."""
    mock_ssh = MagicMock()
    mgr = SlurmManager(mock_ssh)
    assert mgr.ssh is mock_ssh


def test_pbs_script_has_sbatch():
    """JobScriptGenerator with scheduler='slurm' produces #SBATCH directives, not #PBS."""
    adapter = OpenFOAMAdapter()
    cfg = JobScriptConfig(scheduler="slurm", ncpus=4, queue="workq")
    gen = JobScriptGenerator(adapter, cfg)
    script = gen.render(job_name="slurm_test")

    assert "#SBATCH" in script, f"Expected #SBATCH in script:\n{script}"
    assert "#PBS" not in script, f"Did not expect #PBS in Slurm script:\n{script}"


def test_engine_get_scheduler_returns_slurm(tmp_path: Path):
    """Engine.get_scheduler() returns SlurmManager when scheduler.type='slurm'."""
    engine = _make_engine(tmp_path, scheduler_type="slurm")
    scheduler = engine.get_scheduler()
    assert isinstance(scheduler, SlurmManager), (
        f"Expected SlurmManager, got {type(scheduler).__name__}"
    )


def test_engine_get_scheduler_returns_pbs(tmp_path: Path):
    """Engine.get_scheduler() returns PBSManager when scheduler.type='pbs'."""
    engine = _make_engine(tmp_path, scheduler_type="pbs")
    scheduler = engine.get_scheduler()
    assert isinstance(scheduler, PBSManager), (
        f"Expected PBSManager, got {type(scheduler).__name__}"
    )
