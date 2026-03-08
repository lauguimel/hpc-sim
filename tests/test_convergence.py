"""
Tests for ConvergenceMonitor and OpenFOAMAdapter.parse_log().

No SSH, no real DB connections where avoidable — pure Python.
"""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from hpc_sim.convergence import ConvergenceMonitor, _is_walltime_error
from hpc_sim.core.db import CaseDatabase
from hpc_sim.core.state import CaseState
from hpc_sim.solvers.openfoam import OpenFOAMAdapter


# ── Synthetic log fixtures ────────────────────────────────────────────────────

SIMPLE_LOG = """\
/*---------------------------------------------------------------------------*\\
  =========                 |
  \\\\      /  F ield         | OpenFOAM: The Open Source CFD Toolbox
   \\\\    /   O peration     |
    \\\\  /    A nd           |
     \\\\/     M anipulation  |
\\*---------------------------------------------------------------------------*/
Build  : 22
Exec   : simpleFoam -parallel
Date   : Jan 01 2024
Time   : 00:00:00

Time = 1

Courant Number mean: 0.1 max: 0.45
Solving for Ux, Initial residual = 0.05, Final residual = 1e-06, No Iterations 5
Solving for Uy, Initial residual = 0.04, Final residual = 1e-06, No Iterations 5
Solving for p, Initial residual = 0.08, Final residual = 1e-07, No Iterations 10

Time = 2

Courant Number mean: 0.09 max: 0.40
Solving for Ux, Initial residual = 0.01, Final residual = 5e-07, No Iterations 4
Solving for Uy, Initial residual = 0.009, Final residual = 4e-07, No Iterations 4
Solving for p, Initial residual = 0.02, Final residual = 8e-08, No Iterations 8

Time = 3

Courant Number mean: 0.08 max: 0.38
Solving for Ux, Initial residual = 0.001, Final residual = 1e-08, No Iterations 3
Solving for Uy, Initial residual = 0.001, Final residual = 1e-08, No Iterations 3
Solving for p, Initial residual = 0.002, Final residual = 5e-09, No Iterations 6

End
"""

WALLTIME_LOG = """\
Time = 5

Solving for Ux, Initial residual = 0.1, Final residual = 1e-05, No Iterations 5
PBS: job killed: walltime 3600 exceeded
"""

SLURM_WALLTIME_LOG = """\
Time = 10

Solving for Ux, Initial residual = 0.05, Final residual = 1e-05, No Iterations 5
slurmstepd: error: *** JOB 12345 ON node01 CANCELLED AT 2024-01-01T12:00:00 DUE TO TIME LIMIT ***
"""


# ── parse_log tests ───────────────────────────────────────────────────────────

class TestParseLog:
    """Tests for OpenFOAMAdapter.parse_log() — pure string parsing, no SSH."""

    def setup_method(self):
        self.adapter = OpenFOAMAdapter()

    def test_parse_log_extracts_residuals(self):
        """Feed a synthetic OpenFOAM log; assert residuals, converged, latest_time."""
        log = self.adapter.parse_log(SIMPLE_LOG)

        # latest_time
        assert log.latest_time == 3.0

        # converged flag (End line present)
        assert log.converged is True

        # residuals dict has expected fields
        assert "Ux" in log.residuals
        assert "Uy" in log.residuals
        assert "p" in log.residuals

        # Three time steps => three residual entries per field
        assert len(log.residuals["Ux"]) == 3
        assert len(log.residuals["p"]) == 3

        # First residual for Ux at t=1
        assert abs(log.residuals["Ux"][0] - 0.05) < 1e-9

        # times list
        assert log.times == [1.0, 2.0, 3.0]

    def test_parse_log_courant_extracted(self):
        log = self.adapter.parse_log(SIMPLE_LOG)
        assert len(log.courant_max) == 3
        assert abs(log.courant_max[0] - 0.45) < 1e-9

    def test_parse_log_no_end_not_converged(self):
        """A log without 'End' should have converged=None (not True)."""
        partial = SIMPLE_LOG.replace("End\n", "")
        log = self.adapter.parse_log(partial)
        assert log.converged is not True

    def test_parse_log_walltime_error(self):
        """PBS walltime line triggers error_message and converged=False."""
        log = self.adapter.parse_log(WALLTIME_LOG)
        assert log.error_message is not None
        assert "walltime" in log.error_message.lower()
        assert log.converged is False

    def test_parse_log_slurm_time_limit(self):
        """Slurm TIME LIMIT line triggers error_message and converged=False."""
        log = self.adapter.parse_log(SLURM_WALLTIME_LOG)
        assert log.error_message is not None
        assert log.converged is False

    def test_parse_log_empty_string(self):
        """Empty log string returns empty SolverLog without raising."""
        log = self.adapter.parse_log("")
        assert log.times == []
        assert log.residuals == {}
        assert log.latest_time is None
        assert log.converged is None


# ── _is_walltime_error helper ─────────────────────────────────────────────────

def test_walltime_helper_pbs():
    assert _is_walltime_error("PBS: job killed: walltime 3600 exceeded")

def test_walltime_helper_slurm():
    assert _is_walltime_error("DUE TO TIME LIMIT")

def test_walltime_helper_negative():
    assert not _is_walltime_error("FOAM FATAL ERROR: diverged")


# ── ConvergenceMonitor.poll() tests ──────────────────────────────────────────

class TestStallDetection:
    """Stall detection via ConvergenceMonitor — uses in-memory DB, mocked SSH."""

    def _make_db_with_running_case(self, case_id: str = "c001") -> CaseDatabase:
        db = CaseDatabase(":memory:")
        db.add_case(case_id, remote_dir="/remote/c001")
        # Transition: created -> generated -> uploaded -> submitted -> running
        db.update_state(case_id, CaseState.GENERATED)
        db.update_state(case_id, CaseState.UPLOADED)
        db.update_state(case_id, CaseState.SUBMITTED)
        db.update_state(case_id, CaseState.RUNNING)
        return db

    def _make_ssh_returning(self, log_text: str) -> MagicMock:
        ssh = MagicMock()
        result = MagicMock()
        result.returncode = 0
        result.stdout = log_text
        ssh.run.return_value = result
        return ssh

    def test_no_stall_on_first_polls(self):
        """A single poll should never trigger stall (below threshold)."""
        db = self._make_db_with_running_case()
        ssh = self._make_ssh_returning(SIMPLE_LOG)
        adapter = OpenFOAMAdapter()
        monitor = ConvergenceMonitor(stall_threshold=3)

        actions = monitor.poll(db, ssh, adapter)
        assert actions.get("c001") in ("updated", "completed")
        assert db.get_state("c001") != CaseState.FAILED

    def test_stall_detection_marks_failed(self):
        """After stall_threshold polls with no time progress, case -> FAILED."""
        db = self._make_db_with_running_case()

        # Log that never advances (latest_time always 5.0, no End)
        frozen_log = "Time = 5\n\nSolving for Ux, Initial residual = 0.1, Final residual = 1e-3, No Iterations 5\n"
        ssh = self._make_ssh_returning(frozen_log)
        adapter = OpenFOAMAdapter()
        monitor = ConvergenceMonitor(stall_threshold=3)

        # Poll 3 times — threshold reached on the 3rd
        for _ in range(3):
            actions = monitor.poll(db, ssh, adapter)

        assert actions.get("c001") == "stalled"
        assert db.get_state("c001") == CaseState.FAILED

    def test_walltime_detection_in_poll(self):
        """poll() transitions RUNNING case to WALLTIME when log has walltime error."""
        db = self._make_db_with_running_case()
        ssh = self._make_ssh_returning(WALLTIME_LOG)
        adapter = OpenFOAMAdapter()
        monitor = ConvergenceMonitor(stall_threshold=3)

        actions = monitor.poll(db, ssh, adapter)
        assert actions.get("c001") == "walltime"
        assert db.get_state("c001") == CaseState.WALLTIME

    def test_completed_transition(self):
        """A log ending with 'End' causes RUNNING -> COMPLETED."""
        db = self._make_db_with_running_case()
        ssh = self._make_ssh_returning(SIMPLE_LOG)
        adapter = OpenFOAMAdapter()
        monitor = ConvergenceMonitor(stall_threshold=3)

        actions = monitor.poll(db, ssh, adapter)
        assert actions.get("c001") == "completed"
        assert db.get_state("c001") == CaseState.COMPLETED

    def test_results_stored_after_poll(self):
        """After a successful poll, residuals are written into case results."""
        db = self._make_db_with_running_case()
        ssh = self._make_ssh_returning(SIMPLE_LOG)
        adapter = OpenFOAMAdapter()
        monitor = ConvergenceMonitor(stall_threshold=3)

        monitor.poll(db, ssh, adapter)
        case = db.get_case("c001")
        # Results should contain residuals
        assert "residuals" in case["results"] or "latest_time" in case["results"]

    def test_case_ids_filter(self):
        """case_ids parameter restricts which cases are polled."""
        db = self._make_db_with_running_case("c001")
        db.add_case("c002", remote_dir="/remote/c002")
        db.update_state("c002", CaseState.GENERATED)
        db.update_state("c002", CaseState.UPLOADED)
        db.update_state("c002", CaseState.SUBMITTED)
        db.update_state("c002", CaseState.RUNNING)

        ssh = self._make_ssh_returning(SIMPLE_LOG)
        adapter = OpenFOAMAdapter()
        monitor = ConvergenceMonitor(stall_threshold=3)

        actions = monitor.poll(db, ssh, adapter, case_ids=["c001"])
        assert "c001" in actions
        assert "c002" not in actions
