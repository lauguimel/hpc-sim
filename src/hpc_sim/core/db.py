"""
SQLite-backed case database for simulation orchestration.

:class:`CaseDatabase` is the single source of truth for case metadata,
state tracking, job history, and action audit trail.  It replaces the
fragile JSON manifest approach and scales to thousands of cases.

Usage::

    with CaseDatabase("project.db") as db:
        db.add_case("case_001", parameters={"Ra": 1e3, "Pr": 0.71})
        db.update_state("case_001", CaseState.GENERATED)
        print(db.count_by_state())
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd

from .state import CaseState, validate_transition

# Mapping from CaseState to the timestamp column that should be set
_STATE_TIMESTAMP: dict[CaseState, str] = {
    CaseState.GENERATED: "generated_at",
    CaseState.UPLOADED: "uploaded_at",
    CaseState.SUBMITTED: "submitted_at",
    CaseState.COMPLETED: "completed_at",
    CaseState.DOWNLOADED: "downloaded_at",
}

_SCHEMA_VERSION = 3


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class CaseDatabase:
    """SQLite database for managing OpenFOAM simulation cases.

    Args:
        db_path: Path to the SQLite file, or ``":memory:"`` for in-memory.
        create: Create tables if they don't exist.
    """

    def __init__(self, db_path: Path | str, *, create: bool = True) -> None:
        self.path = Path(db_path) if db_path != ":memory:" else db_path
        self._conn = sqlite3.connect(
            str(db_path),
            detect_types=sqlite3.PARSE_DECLTYPES,
            check_same_thread=False,
        )
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA foreign_keys=ON")
        if create:
            self._create_tables()

    def close(self) -> None:
        """Close the database connection."""
        self._conn.close()

    def __enter__(self) -> CaseDatabase:
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()

    # ------------------------------------------------------------------ #
    # Schema
    # ------------------------------------------------------------------ #

    def _create_tables(self) -> None:
        cur = self._conn.cursor()
        cur.executescript("""
            CREATE TABLE IF NOT EXISTS cases (
                case_id       TEXT PRIMARY KEY,
                group_name    TEXT,
                parameters    TEXT NOT NULL DEFAULT '{}',
                local_dir     TEXT,
                remote_dir    TEXT,
                state         TEXT NOT NULL DEFAULT 'created',
                job_id        TEXT,
                pbs_exit_code INTEGER,
                end_time      REAL,
                latest_time   REAL DEFAULT 0.0,
                n_restarts    INTEGER DEFAULT 0,
                warm_source   TEXT,
                solver        TEXT,
                template_type TEXT,
                mesh_type     TEXT,
                ncpus         INTEGER,
                parent_case_id   TEXT DEFAULT NULL,
                cascade_group_id TEXT DEFAULT NULL,
                cascade_level    INTEGER DEFAULT NULL,
                error_message TEXT,
                error_count   INTEGER DEFAULT 0,
                results       TEXT DEFAULT '{}',
                created_at    TEXT NOT NULL,
                updated_at    TEXT NOT NULL,
                generated_at  TEXT,
                uploaded_at   TEXT,
                submitted_at  TEXT,
                completed_at  TEXT,
                downloaded_at TEXT
            );

            CREATE INDEX IF NOT EXISTS idx_state ON cases(state);
            CREATE INDEX IF NOT EXISTS idx_group ON cases(group_name);
            CREATE INDEX IF NOT EXISTS idx_group_state ON cases(group_name, state);

            CREATE TABLE IF NOT EXISTS state_log (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                case_id    TEXT NOT NULL REFERENCES cases(case_id),
                from_state TEXT NOT NULL,
                to_state   TEXT NOT NULL,
                timestamp  TEXT NOT NULL,
                details    TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_state_log_case ON state_log(case_id);

            CREATE TABLE IF NOT EXISTS action_log (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                case_id    TEXT NOT NULL REFERENCES cases(case_id),
                action     TEXT NOT NULL,
                details    TEXT NOT NULL,
                timestamp  TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_action_log_case ON action_log(case_id);

            CREATE TABLE IF NOT EXISTS job_history (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                case_id       TEXT NOT NULL REFERENCES cases(case_id),
                job_id        TEXT NOT NULL,
                mode          TEXT,
                state         TEXT,
                exit_code     INTEGER,
                walltime_used TEXT,
                ncpus         INTEGER,
                submitted_at  TEXT,
                finished_at   TEXT,
                error_message TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_job_history_case ON job_history(case_id);

            CREATE TABLE IF NOT EXISTS schema_version (
                version    INTEGER PRIMARY KEY,
                applied_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS projects (
                project_id   TEXT PRIMARY KEY,
                name         TEXT NOT NULL,
                profile_path TEXT,
                local_base   TEXT,
                remote_base  TEXT,
                created_at   TEXT DEFAULT (datetime('now'))
            );
        """)
        # Record schema version
        cur.execute(
            "INSERT OR IGNORE INTO schema_version (version, applied_at) VALUES (?, ?)",
            (_SCHEMA_VERSION, _now()),
        )
        self._conn.commit()
        self._migrate()

    # ------------------------------------------------------------------ #
    # Schema migration
    # ------------------------------------------------------------------ #

    def _migrate(self) -> None:
        """Apply incremental schema migrations for existing databases.

        Uses column presence (PRAGMA table_info) rather than schema_version to
        determine whether migration is needed.  This is safe even if the
        schema_version table was already updated by _create_tables.
        """
        existing_cols = {
            r["name"]
            for r in self._conn.execute("PRAGMA table_info(cases)").fetchall()
        }
        new_cols = [
            ("parent_case_id",   "TEXT DEFAULT NULL"),
            ("cascade_group_id", "TEXT DEFAULT NULL"),
            ("cascade_level",    "INTEGER DEFAULT NULL"),
            ("project_id",       "TEXT DEFAULT NULL"),
        ]
        needs_migration = any(col not in existing_cols for col, _ in new_cols)
        if not needs_migration:
            return

        for col, col_def in new_cols:
            if col not in existing_cols:
                self._conn.execute(f"ALTER TABLE cases ADD COLUMN {col} {col_def}")
        self._conn.execute(
            "INSERT OR IGNORE INTO schema_version (version, applied_at) VALUES (?, ?)",
            (3, _now()),
        )
        self._conn.commit()

    # ------------------------------------------------------------------ #
    # CRUD
    # ------------------------------------------------------------------ #

    def add_case(
        self,
        case_id: str,
        *,
        parameters: dict | None = None,
        group_name: str | None = None,
        **kwargs: Any,
    ) -> None:
        """Add a single case to the database.

        Args:
            case_id: Unique case identifier.
            parameters: Physical parameters as a dict (stored as JSON).
            group_name: Optional batch/sweep group name.
            **kwargs: Additional column values (e.g. ``solver``, ``ncpus``).
        """
        now = _now()
        params_json = json.dumps(parameters or {})

        cols = [
            "case_id", "group_name", "parameters", "created_at", "updated_at",
        ]
        vals: list[Any] = [case_id, group_name, params_json, now, now]

        for col in (
            "local_dir", "remote_dir", "solver", "template_type", "mesh_type",
            "ncpus", "end_time", "warm_source", "project_id",
        ):
            if col in kwargs:
                cols.append(col)
                vals.append(kwargs[col])

        placeholders = ", ".join("?" for _ in cols)
        col_names = ", ".join(cols)
        self._conn.execute(
            f"INSERT INTO cases ({col_names}) VALUES ({placeholders})", vals
        )
        self._conn.commit()

    def add_cases(self, cases: list[dict]) -> int:
        """Bulk-add cases.

        Each dict must contain ``"case_id"`` and optionally ``"parameters"``,
        ``"group_name"``, and other column values.

        Returns:
            Number of cases added.
        """
        count = 0
        for case in cases:
            case_id = case.pop("case_id")
            parameters = case.pop("parameters", None)
            group_name = case.pop("group_name", None)
            self.add_case(
                case_id, parameters=parameters, group_name=group_name, **case
            )
            count += 1
        return count

    def get_case(self, case_id: str) -> dict | None:
        """Get a case by ID.  Returns ``None`` if not found."""
        row = self._conn.execute(
            "SELECT * FROM cases WHERE case_id = ?", (case_id,)
        ).fetchone()
        if row is None:
            return None
        d = dict(row)
        d["parameters"] = json.loads(d["parameters"])
        d["results"] = json.loads(d["results"])
        return d

    def delete_case(self, case_id: str) -> bool:
        """Delete a case and its log entries.  Returns ``True`` if found."""
        cur = self._conn.cursor()
        cur.execute("DELETE FROM state_log WHERE case_id = ?", (case_id,))
        cur.execute("DELETE FROM action_log WHERE case_id = ?", (case_id,))
        cur.execute("DELETE FROM job_history WHERE case_id = ?", (case_id,))
        cur.execute("DELETE FROM cases WHERE case_id = ?", (case_id,))
        self._conn.commit()
        return cur.rowcount > 0

    # ------------------------------------------------------------------ #
    # State machine
    # ------------------------------------------------------------------ #

    def update_state(
        self,
        case_id: str,
        new_state: CaseState,
        *,
        details: str | None = None,
        **updates: Any,
    ) -> bool:
        """Atomically transition a case to a new state.

        Uses ``WHERE state = <current>`` for compare-and-swap semantics.
        Validates the transition against :data:`state.VALID_TRANSITIONS`.
        Logs the transition in ``state_log``.

        Args:
            case_id: Case to update.
            new_state: Target state.
            details: Optional JSON-serializable context for the audit log.
            **updates: Additional column updates (e.g. ``job_id``, ``latest_time``).

        Returns:
            ``True`` if the transition succeeded.
        """
        current = self.get_state(case_id)
        if current is None:
            return False

        if not validate_transition(current, new_state):
            return False

        now = _now()
        set_clauses = ["state = ?", "updated_at = ?"]
        params: list[Any] = [new_state.value, now]

        # Set the timestamp column for the new state
        ts_col = _STATE_TIMESTAMP.get(new_state)
        if ts_col:
            set_clauses.append(f"{ts_col} = ?")
            params.append(now)

        # Additional column updates
        for col, val in updates.items():
            set_clauses.append(f"{col} = ?")
            params.append(val)

        params.extend([case_id, current.value])
        sql = (
            f"UPDATE cases SET {', '.join(set_clauses)} "
            f"WHERE case_id = ? AND state = ?"
        )
        cur = self._conn.execute(sql, params)

        if cur.rowcount == 0:
            return False

        # Audit log
        self._conn.execute(
            "INSERT INTO state_log (case_id, from_state, to_state, timestamp, details) "
            "VALUES (?, ?, ?, ?, ?)",
            (case_id, current.value, new_state.value, now,
             json.dumps(details) if details else None),
        )
        self._conn.commit()
        return True

    def get_state(self, case_id: str) -> CaseState | None:
        """Get the current state of a case."""
        row = self._conn.execute(
            "SELECT state FROM cases WHERE case_id = ?", (case_id,)
        ).fetchone()
        if row is None:
            return None
        return CaseState(row["state"])

    # ------------------------------------------------------------------ #
    # Queries
    # ------------------------------------------------------------------ #

    def list_cases(
        self,
        *,
        group_name: str | None = None,
        state: CaseState | list[CaseState] | None = None,
    ) -> list[dict]:
        """List cases with optional filters.

        Args:
            group_name: Filter by group.
            state: Filter by one or more states.

        Returns:
            List of case dicts.
        """
        clauses: list[str] = []
        params: list[Any] = []

        if group_name is not None:
            clauses.append("group_name = ?")
            params.append(group_name)

        if state is not None:
            if isinstance(state, list):
                placeholders = ", ".join("?" for _ in state)
                clauses.append(f"state IN ({placeholders})")
                params.extend(s.value for s in state)
            else:
                clauses.append("state = ?")
                params.append(state.value)

        where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = self._conn.execute(
            f"SELECT * FROM cases{where} ORDER BY case_id", params
        ).fetchall()

        result = []
        for row in rows:
            d = dict(row)
            d["parameters"] = json.loads(d["parameters"])
            d["results"] = json.loads(d["results"])
            result.append(d)
        return result

    def get_all_cases(self) -> list[dict]:
        """Return all cases in the database (alias for :meth:`list_cases`)."""
        return self.list_cases()

    def count_by_state(self, group_name: str | None = None) -> dict[str, int]:
        """Count cases grouped by state.

        Returns:
            Mapping ``state_value -> count``.
        """
        if group_name is not None:
            rows = self._conn.execute(
                "SELECT state, COUNT(*) AS n FROM cases WHERE group_name = ? GROUP BY state",
                (group_name,),
            ).fetchall()
        else:
            rows = self._conn.execute(
                "SELECT state, COUNT(*) AS n FROM cases GROUP BY state"
            ).fetchall()
        return {row["state"]: row["n"] for row in rows}

    def to_dataframe(
        self,
        *,
        group_name: str | None = None,
        state: CaseState | list[CaseState] | None = None,
    ) -> pd.DataFrame:
        """Return cases as a pandas DataFrame."""
        cases = self.list_cases(group_name=group_name, state=state)
        return pd.DataFrame(cases)

    # ------------------------------------------------------------------ #
    # Job tracking
    # ------------------------------------------------------------------ #

    def set_job_id(self, case_id: str, job_id: str) -> None:
        """Set the current PBS job ID for a case."""
        self._conn.execute(
            "UPDATE cases SET job_id = ?, updated_at = ? WHERE case_id = ?",
            (job_id, _now(), case_id),
        )
        self._conn.commit()

    def get_active_jobs(self) -> dict[str, str]:
        """Get all cases with active PBS jobs.

        Returns:
            Mapping ``job_id -> case_id``.
        """
        rows = self._conn.execute(
            "SELECT job_id, case_id FROM cases "
            "WHERE state IN ('submitted', 'queued', 'running') AND job_id IS NOT NULL"
        ).fetchall()
        return {row["job_id"]: row["case_id"] for row in rows}

    # ------------------------------------------------------------------ #
    # Bulk updates (for monitor)
    # ------------------------------------------------------------------ #

    def bulk_update_progress(self, updates: list[dict]) -> int:
        """Bulk-update latest_time and optionally state for multiple cases.

        Each dict must contain ``"case_id"`` and ``"latest_time"``,
        and optionally ``"state"`` (as a string value).

        Returns:
            Number of rows updated.
        """
        now = _now()
        count = 0
        for u in updates:
            case_id = u["case_id"]
            latest_time = u["latest_time"]

            set_parts = ["latest_time = ?", "updated_at = ?"]
            params: list[Any] = [latest_time, now]

            if "state" in u:
                new_state_str = u["state"]
                current = self.get_state(case_id)
                if current and current.value != new_state_str:
                    new_state = CaseState(new_state_str)
                    if validate_transition(current, new_state):
                        set_parts.append("state = ?")
                        params.append(new_state_str)
                        # Log transition
                        self._conn.execute(
                            "INSERT INTO state_log "
                            "(case_id, from_state, to_state, timestamp, details) "
                            "VALUES (?, ?, ?, ?, ?)",
                            (case_id, current.value, new_state_str, now, None),
                        )

            params.append(case_id)
            cur = self._conn.execute(
                f"UPDATE cases SET {', '.join(set_parts)} WHERE case_id = ?",
                params,
            )
            count += cur.rowcount
        self._conn.commit()
        return count

    # ------------------------------------------------------------------ #
    # Results
    # ------------------------------------------------------------------ #

    def set_results(self, case_id: str, results: dict) -> None:
        """Store analysis results for a case (as JSON)."""
        self._conn.execute(
            "UPDATE cases SET results = ?, updated_at = ? WHERE case_id = ?",
            (json.dumps(results), _now(), case_id),
        )
        self._conn.commit()

    # ------------------------------------------------------------------ #
    # Audit — state log
    # ------------------------------------------------------------------ #

    def get_state_history(self, case_id: str) -> list[dict]:
        """Get the full state transition history for a case."""
        rows = self._conn.execute(
            "SELECT * FROM state_log WHERE case_id = ? ORDER BY id",
            (case_id,),
        ).fetchall()
        return [dict(r) for r in rows]

    # ------------------------------------------------------------------ #
    # Audit — action log
    # ------------------------------------------------------------------ #

    def log_action(self, case_id: str, action: str, details: dict) -> None:
        """Record a user action in the audit trail.

        Args:
            case_id: Affected case.
            action: Action type (e.g. ``"modify_param"``, ``"submit"``).
            details: Context dict (e.g. ``{"dict": "...", "key": "...", "old": ..., "new": ...}``).
        """
        self._conn.execute(
            "INSERT INTO action_log (case_id, action, details, timestamp) "
            "VALUES (?, ?, ?, ?)",
            (case_id, action, json.dumps(details), _now()),
        )
        self._conn.commit()

    def get_action_history(self, case_id: str | None = None) -> list[dict]:
        """Get action history, optionally filtered by case."""
        if case_id:
            rows = self._conn.execute(
                "SELECT * FROM action_log WHERE case_id = ? ORDER BY id",
                (case_id,),
            ).fetchall()
        else:
            rows = self._conn.execute(
                "SELECT * FROM action_log ORDER BY id"
            ).fetchall()
        result = []
        for r in rows:
            d = dict(r)
            d["details"] = json.loads(d["details"])
            result.append(d)
        return result

    # ------------------------------------------------------------------ #
    # Job history
    # ------------------------------------------------------------------ #

    def log_job(
        self,
        case_id: str,
        job_id: str,
        mode: str,
        **kwargs: Any,
    ) -> None:
        """Record a PBS job submission.

        Args:
            case_id: Case that owns the job.
            job_id: PBS job ID (e.g. ``"12345.aqua"``).
            mode: Submission mode (``"allrun"`` or ``"allcontinue"``).
            **kwargs: Optional: ``ncpus``, ``submitted_at``.
        """
        self._conn.execute(
            "INSERT INTO job_history "
            "(case_id, job_id, mode, ncpus, submitted_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (case_id, job_id, mode,
             kwargs.get("ncpus"), kwargs.get("submitted_at", _now())),
        )
        self._conn.commit()

    def get_job_history(self, case_id: str | None = None) -> list[dict]:
        """Get job history, optionally filtered by case."""
        if case_id:
            rows = self._conn.execute(
                "SELECT * FROM job_history WHERE case_id = ? ORDER BY id",
                (case_id,),
            ).fetchall()
        else:
            rows = self._conn.execute(
                "SELECT * FROM job_history ORDER BY id"
            ).fetchall()
        return [dict(r) for r in rows]

    def update_job(self, job_id: str, **kwargs: Any) -> None:
        """Update a job record after completion.

        Args:
            job_id: PBS job ID.
            **kwargs: Columns to update (e.g. ``exit_code``, ``state``,
                ``walltime_used``, ``finished_at``, ``error_message``).
        """
        if not kwargs:
            return
        set_parts = []
        params: list[Any] = []
        for col in ("state", "exit_code", "walltime_used", "finished_at",
                     "error_message", "ncpus"):
            if col in kwargs:
                set_parts.append(f"{col} = ?")
                params.append(kwargs[col])
        if not set_parts:
            return
        params.append(job_id)
        self._conn.execute(
            f"UPDATE job_history SET {', '.join(set_parts)} WHERE job_id = ?",
            params,
        )
        self._conn.commit()

    # ------------------------------------------------------------------ #
    # Cascade tracking
    # ------------------------------------------------------------------ #

    def set_cascade_info(
        self,
        case_id: str,
        *,
        cascade_group_id: str,
        cascade_level: int,
        parent_case_id: str | None = None,
    ) -> None:
        """Tag a case as part of a cascade multi-resolution chain.

        Args:
            case_id: Case identifier.
            cascade_group_id: Shared ID for all levels of the cascade (e.g. ``"cascade_perdigao_231deg_2017050422"``).
            cascade_level: 0-based level index (0 = coarsest, N-1 = finest).
            parent_case_id: ID of the previous (coarser) case this was initialised from.
        """
        self._conn.execute(
            "UPDATE cases SET cascade_group_id = ?, cascade_level = ?, "
            "parent_case_id = ?, updated_at = ? WHERE case_id = ?",
            (cascade_group_id, cascade_level, parent_case_id, _now(), case_id),
        )
        self._conn.commit()

    def get_cascade_chain(self, cascade_group_id: str) -> list[dict]:
        """Return all cases in a cascade group, ordered by level.

        Args:
            cascade_group_id: The cascade group identifier.

        Returns:
            List of case dicts ordered by ``cascade_level`` ascending.
        """
        rows = self._conn.execute(
            "SELECT * FROM cases WHERE cascade_group_id = ? ORDER BY cascade_level",
            (cascade_group_id,),
        ).fetchall()
        result = []
        for row in rows:
            d = dict(row)
            d["parameters"] = json.loads(d["parameters"])
            d["results"] = json.loads(d["results"])
            result.append(d)
        return result

    def list_cascade_groups(self) -> list[str]:
        """Return all distinct cascade group IDs in the database."""
        rows = self._conn.execute(
            "SELECT DISTINCT cascade_group_id FROM cases "
            "WHERE cascade_group_id IS NOT NULL ORDER BY cascade_group_id"
        ).fetchall()
        return [r["cascade_group_id"] for r in rows]

    # ------------------------------------------------------------------ #
    # Projects
    # ------------------------------------------------------------------ #

    def add_project(
        self,
        project_id: str,
        name: str,
        profile_path: str | None = None,
        local_base: str | None = None,
        remote_base: str | None = None,
    ) -> None:
        """Add or replace a project record.

        Args:
            project_id: Unique project identifier.
            name: Human-readable project name.
            profile_path: Path to HPC profile YAML (optional).
            local_base: Local base directory for cases (optional).
            remote_base: Remote base directory for cases (optional).
        """
        self._conn.execute(
            "INSERT OR REPLACE INTO projects "
            "(project_id, name, profile_path, local_base, remote_base) "
            "VALUES (?, ?, ?, ?, ?)",
            (project_id, name, profile_path, local_base, remote_base),
        )
        self._conn.commit()

    def list_projects(self) -> list[dict]:
        """Return all projects as a list of dicts."""
        rows = self._conn.execute(
            "SELECT * FROM projects ORDER BY project_id"
        ).fetchall()
        return [dict(r) for r in rows]

    def get_project_summary(self) -> list[dict]:
        """Return projects with per-state case counts.

        Returns:
            List of dicts with keys ``project_id``, ``name``,
            ``profile_path``, and ``counts`` (a dict mapping state
            names to counts, plus ``total``).
        """
        projects = self.list_projects()
        result = []
        for proj in projects:
            pid = proj["project_id"]
            rows = self._conn.execute(
                "SELECT state, COUNT(*) AS n FROM cases "
                "WHERE project_id = ? GROUP BY state",
                (pid,),
            ).fetchall()
            counts: dict[str, int] = {r["state"]: r["n"] for r in rows}
            counts["total"] = sum(counts.values())
            result.append({
                "project_id": pid,
                "name": proj["name"],
                "profile_path": proj["profile_path"],
                "counts": counts,
            })
        return result

    # ------------------------------------------------------------------ #
    # Migration
    # ------------------------------------------------------------------ #

    def import_from_v1(self, cases: list[dict]) -> int:
        """Import cases from v1 ``CaseBatch.summary_table()`` format.

        Args:
            cases: List of dicts with keys ``name``, ``status``,
                ``latest_time``, ``end_time``.

        Returns:
            Number of cases imported.
        """
        _v1_status_map = {
            "unknown": CaseState.CREATED,
            "not_found": CaseState.CREATED,
            "empty": CaseState.UPLOADED,
            "running": CaseState.RUNNING,
            "stopped_walltime": CaseState.WALLTIME,
            "completed": CaseState.COMPLETED,
            "failed": CaseState.FAILED,
        }
        count = 0
        for row in cases:
            state = _v1_status_map.get(row.get("status", ""), CaseState.CREATED)
            now = _now()
            self._conn.execute(
                "INSERT OR IGNORE INTO cases "
                "(case_id, state, latest_time, end_time, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (row["name"], state.value,
                 row.get("latest_time", 0.0), row.get("end_time", 0.0),
                 now, now),
            )
            count += 1
        self._conn.commit()
        return count
