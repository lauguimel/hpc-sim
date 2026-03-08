"""
ProjectImporter — load simulation cases into :class:`CaseDatabase`.

Supports two import sources:

* **hpc-sim native manifest** (JSON) — bulk-insert cases with full metadata.
* **Filesystem scan** — detect OpenFOAM case directories by the presence of
  an ``Allrun`` script or a ``*.foam`` sentinel file.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from hpc_sim.core.db import CaseDatabase
from hpc_sim.core.state import CaseState

# Mapping from manifest state strings to CaseState enum values
_STATE_MAP: dict[str, CaseState] = {
    "created":    CaseState.CREATED,
    "generated":  CaseState.GENERATED,
    "uploaded":   CaseState.UPLOADED,
    "submitted":  CaseState.SUBMITTED,
    "queued":     CaseState.QUEUED,
    "running":    CaseState.RUNNING,
    "completed":  CaseState.COMPLETED,
    "done":       CaseState.COMPLETED,
    "failed":     CaseState.FAILED,
    "walltime":   CaseState.WALLTIME,
    "downloaded": CaseState.DOWNLOADED,
    "archived":   CaseState.ARCHIVED,
    "unknown":    CaseState.CREATED,
}


class ProjectImporter:
    """Import simulation cases from external sources into a :class:`CaseDatabase`.

    Args:
        db: An open :class:`CaseDatabase` instance.
    """

    def __init__(self, db: CaseDatabase) -> None:
        self.db = db

    # ------------------------------------------------------------------ #
    # hpc-sim native manifest
    # ------------------------------------------------------------------ #

    def from_hpc_manifest(self, manifest_path: Path) -> list[str]:
        """Load an hpc-sim native JSON manifest and insert cases into the DB.

        The manifest format is::

            {
              "project": "my_project",
              "cases": [
                {
                  "case_id": "case_001",
                  "group": "sweep_A",
                  "parameters": {"Re": 1000},
                  "local_dir": "/data/cases/case_001",
                  "remote_dir": "/scratch/user/case_001",
                  "state": "done",
                  "latest_time": 1000.0
                },
                ...
              ]
            }

        A project record is upserted using the ``"project"`` field as both
        ``project_id`` and ``name``.  Optional top-level keys
        ``"profile_path"``, ``"local_base"``, and ``"remote_base"`` are
        forwarded to :meth:`~CaseDatabase.add_project`.

        Args:
            manifest_path: Path to the JSON manifest file.

        Returns:
            List of inserted ``case_id`` strings (skips duplicates silently).
        """
        manifest_path = Path(manifest_path)
        with manifest_path.open() as fh:
            data = json.load(fh)

        project_id: str = data.get("project", "default")
        self.db.add_project(
            project_id=project_id,
            name=data.get("name", project_id),
            profile_path=data.get("profile_path"),
            local_base=data.get("local_base"),
            remote_base=data.get("remote_base"),
        )

        inserted: list[str] = []
        for case in data.get("cases", []):
            case_id: str = case["case_id"]
            state_str: str = case.get("state", "created").lower()
            state: CaseState = _STATE_MAP.get(state_str, CaseState.CREATED)

            kwargs: dict[str, Any] = {"project_id": project_id}
            for field in ("local_dir", "remote_dir", "solver", "ncpus"):
                if field in case:
                    kwargs[field] = case[field]
            if "latest_time" in case:
                kwargs["end_time"] = case["latest_time"]

            try:
                self.db.add_case(
                    case_id,
                    parameters=case.get("parameters"),
                    group_name=case.get("group"),
                    **kwargs,
                )
                # Force the state directly (bypass state machine for import)
                self.db._conn.execute(
                    "UPDATE cases SET state = ? WHERE case_id = ?",
                    (state.value, case_id),
                )
                self.db._conn.commit()
                inserted.append(case_id)
            except Exception:
                # Duplicate or constraint violation — skip silently
                pass

        return inserted

    # ------------------------------------------------------------------ #
    # Filesystem scan
    # ------------------------------------------------------------------ #

    def from_directory(
        self,
        local_dir: Path,
        project_id: str | None = None,
        pattern: str = "*",
    ) -> list[str]:
        """Scan *local_dir* for OpenFOAM cases and insert them into the DB.

        A directory is recognised as an OpenFOAM case when it contains either:
        * an ``Allrun`` file, or
        * at least one ``*.foam`` sentinel file.

        Metadata (``endTime``, ``deltaT``) is extracted from
        ``system/controlDict`` when present.

        Args:
            local_dir: Root directory to scan (non-recursive).
            project_id: Optional project ID to associate cases with.
            pattern: Glob pattern for sub-directories (default ``"*"``).

        Returns:
            List of inserted ``case_id`` strings.
        """
        local_dir = Path(local_dir)
        inserted: list[str] = []

        for candidate in sorted(local_dir.glob(pattern)):
            if not candidate.is_dir():
                continue
            if not self._is_foam_case(candidate):
                continue

            case_id = candidate.name
            kwargs: dict[str, Any] = {"local_dir": str(candidate)}
            if project_id is not None:
                kwargs["project_id"] = project_id

            # Try to extract endTime from controlDict
            end_time = self._read_end_time(candidate)
            if end_time is not None:
                kwargs["end_time"] = end_time

            try:
                self.db.add_case(case_id, **kwargs)
                inserted.append(case_id)
            except Exception:
                pass

        return inserted

    # ------------------------------------------------------------------ #
    # Helpers
    # ------------------------------------------------------------------ #

    @staticmethod
    def _is_foam_case(path: Path) -> bool:
        """Return True if *path* looks like an OpenFOAM case directory."""
        if (path / "Allrun").exists():
            return True
        if list(path.glob("*.foam")):
            return True
        return False

    @staticmethod
    def _read_end_time(case_dir: Path) -> float | None:
        """Parse ``endTime`` from ``system/controlDict``, returning None on failure."""
        control_dict = case_dir / "system" / "controlDict"
        if not control_dict.exists():
            return None
        try:
            text = control_dict.read_text()
            for line in text.splitlines():
                stripped = line.strip()
                if stripped.startswith("endTime"):
                    parts = stripped.split()
                    if len(parts) >= 2:
                        val = parts[1].rstrip(";")
                        return float(val)
        except Exception:
            pass
        return None
