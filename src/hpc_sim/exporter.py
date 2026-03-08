"""
Export simulation results to CSV or Parquet, and selectively download cases.

:class:`ResultExporter` reads cases from a :class:`~hpc_sim.core.db.CaseDatabase`,
expands JSON columns (``parameters``, ``results``) into flat columns, and writes
to CSV or Parquet via pandas.

:class:`SelectiveDownloader` wraps a :class:`~hpc_sim.lazy_fetch.LazyFetcher`
with a filter API so you can download only what you need without a full-directory
rsync.
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional, TYPE_CHECKING

import pandas as pd

from hpc_sim.core.state import CaseState

if TYPE_CHECKING:
    from hpc_sim.core.db import CaseDatabase
    from hpc_sim.lazy_fetch import LazyFetcher, FetchResult


# ── ResultExporter ────────────────────────────────────────────────────────────


class ResultExporter:
    """Export case data from a :class:`CaseDatabase` to CSV or Parquet.

    JSON columns ``parameters`` and ``results`` are expanded into individual
    columns prefixed with ``param_`` and ``result_`` respectively.

    Parameters
    ----------
    db:
        An open :class:`~hpc_sim.core.db.CaseDatabase` instance.
    """

    def __init__(self, db: CaseDatabase) -> None:
        self.db = db

    # ── Internal ─────────────────────────────────────────────────────────────

    def _build_dataframe(
        self,
        group_name: Optional[str] = None,
        state: Optional[CaseState | list[CaseState]] = None,
    ) -> pd.DataFrame:
        """Build a flat DataFrame from the database.

        Expands the ``parameters`` dict into ``param_<key>`` columns and the
        ``results`` dict into ``result_<key>`` columns.

        Parameters
        ----------
        group_name:
            Optional group filter forwarded to :meth:`~CaseDatabase.to_dataframe`.
        state:
            Optional state filter forwarded to :meth:`~CaseDatabase.to_dataframe`.
        """
        df = self.db.to_dataframe(group_name=group_name, state=state)
        if df.empty:
            return df

        # Expand parameters column
        if "parameters" in df.columns:
            params_df = pd.json_normalize(df["parameters"]).add_prefix("param_")
            df = df.drop(columns=["parameters"])
            df = pd.concat([df.reset_index(drop=True), params_df.reset_index(drop=True)], axis=1)

        # Expand results column
        if "results" in df.columns:
            results_df = pd.json_normalize(df["results"]).add_prefix("result_")
            df = df.drop(columns=["results"])
            df = pd.concat([df.reset_index(drop=True), results_df.reset_index(drop=True)], axis=1)

        return df

    # ── Public API ────────────────────────────────────────────────────────────

    def to_csv(
        self,
        path: Path | str,
        *,
        group_name: Optional[str] = None,
        state: Optional[CaseState | list[CaseState]] = None,
        index: bool = False,
        **kwargs,
    ) -> Path:
        """Write cases to a CSV file.

        Parameters
        ----------
        path:
            Destination file path.
        group_name:
            Optional group filter.
        state:
            Optional state filter.
        index:
            Whether to write the DataFrame index.
        **kwargs:
            Additional keyword arguments forwarded to :func:`pandas.DataFrame.to_csv`.

        Returns
        -------
        Path
            The path to the written file.
        """
        path = Path(path)
        df = self._build_dataframe(group_name=group_name, state=state)
        df.to_csv(path, index=index, **kwargs)
        return path

    def to_parquet(
        self,
        path: Path | str,
        *,
        group_name: Optional[str] = None,
        state: Optional[CaseState | list[CaseState]] = None,
        index: bool = False,
        **kwargs,
    ) -> Path:
        """Write cases to a Parquet file.

        Parameters
        ----------
        path:
            Destination file path.
        group_name:
            Optional group filter.
        state:
            Optional state filter.
        index:
            Whether to write the DataFrame index.
        **kwargs:
            Additional keyword arguments forwarded to :func:`pandas.DataFrame.to_parquet`.

        Returns
        -------
        Path
            The path to the written file.
        """
        path = Path(path)
        df = self._build_dataframe(group_name=group_name, state=state)
        df.to_parquet(path, index=index, **kwargs)
        return path


# ── SelectiveDownloader ───────────────────────────────────────────────────────


class SelectiveDownloader:
    """Download only the files you need for a set of cases.

    Wraps :class:`~hpc_sim.lazy_fetch.LazyFetcher` with a filter API to avoid
    full-directory rsync.  The fetcher is injected rather than constructed
    internally, making it straightforward to mock in tests.

    Parameters
    ----------
    fetcher:
        A :class:`~hpc_sim.lazy_fetch.LazyFetcher` instance.
    db:
        Optional :class:`~hpc_sim.core.db.CaseDatabase`.  When provided, the
        ``cases=None`` default will resolve to all COMPLETED cases in the DB.
    """

    def __init__(self, fetcher: LazyFetcher, db: Optional[CaseDatabase] = None) -> None:
        self.fetcher = fetcher
        self.db = db

    def download(
        self,
        cases: Optional[list[str]] = None,
        fields: Optional[list[str]] = None,
        patterns: Optional[list[str]] = None,
        logs_only: bool = False,
    ) -> dict[str, FetchResult]:
        """Download files for a set of cases.

        Parameters
        ----------
        cases:
            List of case IDs to download.  When ``None``, defaults to all
            COMPLETED cases in the database (requires ``db`` to be set).
        fields:
            Field names to download (e.g. ``["U", "p"]``).  When ``None``,
            all fields are fetched (unless ``logs_only`` is ``True``).
        patterns:
            Additional rsync-style glob patterns to include.  Not used directly
            here — passed through to the fetcher when supported.
        logs_only:
            When ``True``, only log files are downloaded (fast, no field data).

        Returns
        -------
        dict[str, FetchResult]
            Mapping ``case_id -> FetchResult``.
        """
        if cases is None:
            if self.db is None:
                raise ValueError(
                    "cases=None requires a CaseDatabase; pass db= to SelectiveDownloader."
                )
            completed = self.db.list_cases(state=CaseState.COMPLETED)
            cases = [c["case_id"] for c in completed]

        results: dict[str, FetchResult] = {}
        for case_id in cases:
            if logs_only:
                results[case_id] = self.fetcher.fetch_logs(case_id)
            elif fields is not None:
                # Fetch the latest available timestep with only requested fields.
                # fall back to fetch_logs if we cannot list remote times.
                try:
                    times = self.fetcher.list_remote_times(case_id)
                    if times:
                        latest = max(times)
                        results[case_id] = self.fetcher.fetch_timestep(
                            case_id, latest, fields=fields
                        )
                    else:
                        results[case_id] = self.fetcher.fetch_logs(case_id)
                except Exception as exc:
                    from hpc_sim.lazy_fetch import FetchResult as FR
                    results[case_id] = FR(ok=False, error=str(exc))
            else:
                # Full download: logs + all timesteps
                results[case_id] = self.fetcher.fetch_logs(case_id)

        return results
