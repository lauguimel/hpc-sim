"""Unit tests for Engine — no SSH, no real HPC connections."""

from __future__ import annotations

import textwrap
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from hpc_sim.core.db import CaseDatabase


def _make_engine(tmp_path: Path):
    """Construct an Engine with an in-memory DB and mocked SSH/adapter."""
    db_path = tmp_path / "test.db"

    # Patch the heavy dependencies so Engine.__init__ does not open SSH
    with (
        patch("app.engine.SSHExecutor", return_value=MagicMock()),
        patch("app.engine.OpenFOAMAdapter", return_value=MagicMock()),
        patch("app.engine.LazyFetcher", return_value=MagicMock()),
        patch("app.engine.CaseInventoryBuilder", return_value=MagicMock()),
    ):
        from hpc_sim.core.config import HPCConfig
        from app.engine import Engine

        cfg = HPCConfig(
            hpc_host="localhost",
            username="test",
            remote_base_dir="/tmp/remote",
            local_base_dir=str(tmp_path),
        )
        engine = Engine(config=cfg, db_path=db_path)
    return engine


def test_engine_get_all_cases_returns_list(tmp_path: Path):
    """Engine.get_all_cases() returns a list (empty when no cases inserted)."""
    engine = _make_engine(tmp_path)
    result = engine.get_all_cases()
    assert isinstance(result, list)
    assert result == []


def test_engine_launch_sweep_inserts_cases(tmp_path: Path):
    """Engine.launch_sweep() with a minimal YAML inserts cases and returns count."""
    yaml_content = textwrap.dedent("""\
        parameters:
          Re: [100, 200]
          dt: [0.01, 0.001]
    """)
    yaml_path = tmp_path / "sweep.yaml"
    yaml_path.write_text(yaml_content)

    engine = _make_engine(tmp_path)
    count = engine.launch_sweep(str(yaml_path))

    assert count == 4  # 2×2 combinations
    cases = engine.get_all_cases()
    assert len(cases) == 4
