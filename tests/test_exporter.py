"""Tests for ResultExporter and SelectiveDownloader."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, call

import pandas as pd
import pytest

try:
    import pyarrow  # noqa: F401
    _PARQUET_AVAILABLE = True
except ImportError:
    try:
        import fastparquet  # noqa: F401
        _PARQUET_AVAILABLE = True
    except ImportError:
        _PARQUET_AVAILABLE = False

from hpc_sim.core.db import CaseDatabase
from hpc_sim.core.state import CaseState
from hpc_sim.exporter import ResultExporter, SelectiveDownloader
from hpc_sim.lazy_fetch import FetchResult


# ── Helpers ───────────────────────────────────────────────────────────────────


def _make_db_with_cases(n: int = 5) -> CaseDatabase:
    """Create an in-memory DB populated with *n* cases in various states."""
    db = CaseDatabase(":memory:")
    states = [
        CaseState.COMPLETED,
        CaseState.COMPLETED,
        CaseState.COMPLETED,
        CaseState.DOWNLOADED,
        CaseState.FAILED,
    ]
    for i in range(n):
        case_id = f"case_{i:03d}"
        db.add_case(
            case_id,
            parameters={"Re": float(100 * (i + 1)), "Wi": float(i)},
            group_name="sweep_01",
        )
        # Advance state through the required transitions
        target = states[i % len(states)]
        _advance_to(db, case_id, target)
        # Set some results
        db.set_results(case_id, {"Cd": 0.5 + i * 0.1, "residual_final": 1e-6 * (i + 1)})
    return db


def _advance_to(db: CaseDatabase, case_id: str, target: CaseState) -> None:
    """Advance a case through the state machine up to *target*."""
    path = [
        CaseState.GENERATED,
        CaseState.UPLOADED,
        CaseState.SUBMITTED,
        CaseState.RUNNING,
        CaseState.COMPLETED,
        CaseState.DOWNLOADED,
    ]
    failed_path = [
        CaseState.GENERATED,
        CaseState.UPLOADED,
        CaseState.SUBMITTED,
        CaseState.RUNNING,
        CaseState.FAILED,
    ]
    chosen = failed_path if target == CaseState.FAILED else path
    for state in chosen:
        db.update_state(case_id, state)
        if state == target:
            break


# ── Tests ─────────────────────────────────────────────────────────────────────


class TestResultExporter:
    def test_export_csv_round_trip(self, tmp_path: Path) -> None:
        """CSV export round-trip: correct shape and expanded columns."""
        db = _make_db_with_cases(5)
        exporter = ResultExporter(db)
        out = tmp_path / "out.csv"
        exporter.to_csv(out)

        reloaded = pd.read_csv(out)

        # 5 rows
        assert len(reloaded) == 5
        # parameters were expanded
        assert "param_Re" in reloaded.columns
        assert "param_Wi" in reloaded.columns
        # results were expanded
        assert "result_Cd" in reloaded.columns
        assert "result_residual_final" in reloaded.columns
        # raw JSON columns must NOT be present
        assert "parameters" not in reloaded.columns
        assert "results" not in reloaded.columns
        # column count sanity: at least case_id + state + param_* + result_*
        assert reloaded.shape[1] >= 6
        db.close()

    def test_export_csv_values(self, tmp_path: Path) -> None:
        """Values in the CSV match what was inserted."""
        db = _make_db_with_cases(5)
        exporter = ResultExporter(db)
        out = tmp_path / "values.csv"
        exporter.to_csv(out)

        df = pd.read_csv(out).sort_values("case_id").reset_index(drop=True)
        assert df.loc[0, "param_Re"] == pytest.approx(100.0)
        assert df.loc[0, "result_Cd"] == pytest.approx(0.5)
        db.close()

    @pytest.mark.skipif(not _PARQUET_AVAILABLE, reason="pyarrow/fastparquet not installed")
    def test_export_parquet_round_trip(self, tmp_path: Path) -> None:
        """Parquet export produces the same data as CSV."""
        db = _make_db_with_cases(5)
        exporter = ResultExporter(db)
        out = tmp_path / "out.parquet"
        exporter.to_parquet(out)

        df = pd.read_parquet(out)
        assert len(df) == 5
        assert "param_Re" in df.columns
        assert "result_Cd" in df.columns
        db.close()

    def test_export_empty_db(self, tmp_path: Path) -> None:
        """Exporting an empty DB produces a zero-row (or empty) CSV without error."""
        db = CaseDatabase(":memory:")
        exporter = ResultExporter(db)
        out = tmp_path / "empty.csv"
        exporter.to_csv(out)
        # An empty DataFrame writes no rows (and possibly no header); both are acceptable.
        content = out.read_text().strip()
        if content:
            df = pd.read_csv(out)
            assert len(df) == 0
        db.close()


class TestSelectiveDownloader:
    def _make_fetcher(self) -> MagicMock:
        fetcher = MagicMock()
        fetcher.fetch_logs.return_value = FetchResult(ok=True)
        fetcher.fetch_timestep.return_value = FetchResult(ok=True)
        fetcher.list_remote_times.return_value = [0.0, 1.0, 2.0]
        return fetcher

    def test_selective_downloader_logs_only(self) -> None:
        """logs_only=True must call fetch_logs and never fetch_timestep."""
        fetcher = self._make_fetcher()
        downloader = SelectiveDownloader(fetcher)

        results = downloader.download(cases=["case_A", "case_B"], logs_only=True)

        assert results["case_A"].ok
        assert results["case_B"].ok
        assert fetcher.fetch_logs.call_count == 2
        fetcher.fetch_timestep.assert_not_called()

    def test_selective_downloader_with_fields(self) -> None:
        """Providing fields should call fetch_timestep with those fields."""
        fetcher = self._make_fetcher()
        downloader = SelectiveDownloader(fetcher)

        results = downloader.download(cases=["case_X"], fields=["U", "p"])

        assert results["case_X"].ok
        fetcher.fetch_logs.assert_not_called()
        fetcher.fetch_timestep.assert_called_once_with("case_X", 2.0, fields=["U", "p"])

    def test_selective_downloader_defaults_to_completed(self) -> None:
        """cases=None defaults to all COMPLETED cases from the DB."""
        db = _make_db_with_cases(5)
        fetcher = self._make_fetcher()
        downloader = SelectiveDownloader(fetcher, db=db)

        results = downloader.download(logs_only=True)

        completed_ids = {c["case_id"] for c in db.list_cases(state=CaseState.COMPLETED)}
        assert set(results.keys()) == completed_ids
        db.close()

    def test_selective_downloader_no_db_raises(self) -> None:
        """cases=None without a DB must raise ValueError."""
        fetcher = self._make_fetcher()
        downloader = SelectiveDownloader(fetcher)
        with pytest.raises(ValueError, match="CaseDatabase"):
            downloader.download()
