"""Tests for SweepGenerator."""

import textwrap
from pathlib import Path

import pytest

from hpc_sim.core.db import CaseDatabase
from hpc_sim.sweep import SweepGenerator


@pytest.fixture()
def sweep_yaml(tmp_path: Path) -> Path:
    """3-parameter YAML producing 2×3×2 = 12 combinations."""
    config = textwrap.dedent("""\
        parameters:
          alpha: [0.1, 0.2]
          beta: [1, 2, 3]
          gamma: [10, 20]
    """)
    p = tmp_path / "sweep.yaml"
    p.write_text(config)
    return p


def test_sweep_generates_cases(sweep_yaml: Path, tmp_path: Path) -> None:
    db_path = tmp_path / "test.db"
    with CaseDatabase(str(db_path)) as db:
        gen = SweepGenerator(sweep_yaml, db, group_name="test_sweep")
        case_ids = gen.generate()

        # 2 × 3 × 2 = 12 combinations
        assert len(case_ids) == 12

        all_cases = db.get_all_cases()
        assert len(all_cases) == 12

        for case in all_cases:
            # Each case must be in 'created' state
            assert case["state"] == "created"
            # Each case must have all three parameters
            params = case["parameters"]
            assert "alpha" in params
            assert "beta" in params
            assert "gamma" in params

        # Verify the actual parameter values are correct
        param_sets = {
            (c["parameters"]["alpha"], c["parameters"]["beta"], c["parameters"]["gamma"])
            for c in all_cases
        }
        assert len(param_sets) == 12  # all unique combinations
