"""
Unit tests for HomeView engine layer — no Trame imports.

Tests:
  - test_get_project_summary_empty
  - test_get_contextual_actions_done_cases
  - test_get_contextual_actions_mixed_states
"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from hpc_sim.core.db import CaseDatabase


# ── Fixtures ─────────────────────────────────────────────────────────────────


def _make_engine(tmp_path: Path):
    """Construct an Engine with an in-memory DB and mocked SSH/adapter."""
    db_path = tmp_path / "test.db"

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


# ── Tests ─────────────────────────────────────────────────────────────────────


def test_get_project_summary_empty(tmp_path: Path):
    """Empty DB → get_project_summary() returns an empty list."""
    engine = _make_engine(tmp_path)
    result = engine.get_project_summary()
    assert isinstance(result, list)
    assert result == []


def test_get_contextual_actions_done_cases(tmp_path: Path):
    """A case in 'completed' state → actions include 'download' and 'export'."""
    engine = _make_engine(tmp_path)

    engine.db.add_case("case_done_001", parameters={"Re": 100})
    # Force state to 'completed' via a direct DB update (bypass state machine)
    engine.db._conn.execute(
        "UPDATE cases SET state = 'completed' WHERE case_id = 'case_done_001'"
    )
    engine.db._conn.commit()

    actions = engine.get_contextual_actions(["case_done_001"])
    assert "download" in actions
    assert "export" in actions


def test_get_contextual_actions_mixed_states(tmp_path: Path):
    """Cases in 'completed' + 'failed' → actions include both download and retry."""
    engine = _make_engine(tmp_path)

    engine.db.add_case("case_done_002", parameters={"Re": 200})
    engine.db.add_case("case_fail_001", parameters={"Re": 300})

    engine.db._conn.execute(
        "UPDATE cases SET state = 'completed' WHERE case_id = 'case_done_002'"
    )
    engine.db._conn.execute(
        "UPDATE cases SET state = 'failed' WHERE case_id = 'case_fail_001'"
    )
    engine.db._conn.commit()

    actions = engine.get_contextual_actions(["case_done_002", "case_fail_001"])
    assert "download" in actions
    assert "export" in actions
    assert "retry" in actions
    assert "inspect_log" in actions


def test_get_contextual_actions_empty_selection(tmp_path: Path):
    """Empty selection → no actions returned."""
    engine = _make_engine(tmp_path)
    actions = engine.get_contextual_actions([])
    assert actions == []


def test_get_contextual_actions_created_cases(tmp_path: Path):
    """A case in 'created' state → actions include 'submit'."""
    engine = _make_engine(tmp_path)
    engine.db.add_case("case_new_001", parameters={"Re": 50})
    # Default state is 'created'
    actions = engine.get_contextual_actions(["case_new_001"])
    assert "submit" in actions


def test_get_contextual_actions_running_cases(tmp_path: Path):
    """A case in 'running' state → actions include 'poll' and 'cancel'."""
    engine = _make_engine(tmp_path)
    engine.db.add_case("case_run_001", parameters={"Re": 500})
    engine.db._conn.execute(
        "UPDATE cases SET state = 'running' WHERE case_id = 'case_run_001'"
    )
    engine.db._conn.commit()

    actions = engine.get_contextual_actions(["case_run_001"])
    assert "poll" in actions
    assert "cancel" in actions
