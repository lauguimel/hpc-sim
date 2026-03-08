"""
Convergence monitor for running/submitted HPC cases.

Polls SUBMITTED/RUNNING cases from DB, fetches log tails via SSHExecutor,
parses them with a SolverAdapter, and updates DB progress and results.

Does NOT import from core.monitor or core.case.
"""

from __future__ import annotations

import logging
from collections import defaultdict
from typing import TYPE_CHECKING, Optional

from hpc_sim.core.state import CaseState

if TYPE_CHECKING:
    from hpc_sim.core.db import CaseDatabase
    from hpc_sim.core.ssh import SSHExecutor
    from hpc_sim.solvers.base import SolverAdapter

logger = logging.getLogger(__name__)

# States that indicate a case may still be running on the cluster
_ACTIVE_STATES = [CaseState.SUBMITTED, CaseState.RUNNING]

# How many log lines to fetch from the remote (tail -N)
_LOG_TAIL_LINES = 500


class ConvergenceMonitor:
    """Poll active cases, parse solver logs, and update DB state.

    Args:
        stall_threshold: Number of consecutive polls with no ``latest_time``
            progress before a case is marked as FAILED (stalled).
        log_tail_lines: Number of lines to fetch from the remote log file.
    """

    def __init__(
        self,
        stall_threshold: int = 3,
        log_tail_lines: int = _LOG_TAIL_LINES,
    ) -> None:
        self.stall_threshold = stall_threshold
        self.log_tail_lines = log_tail_lines

        # case_id -> list of latest_time values observed (one per poll)
        self._time_history: dict[str, list[Optional[float]]] = defaultdict(list)

    def poll(
        self,
        db: "CaseDatabase",
        ssh: "SSHExecutor",
        adapter: "SolverAdapter",
        *,
        case_ids: Optional[list[str]] = None,
    ) -> dict[str, str]:
        """Poll active cases and update the database.

        Fetches the tail of each case's solver log via SSH, parses it with
        *adapter*, and calls ``db.bulk_update_progress`` and ``db.set_results``.

        Stall detection: if ``latest_time`` has not changed for
        ``stall_threshold`` consecutive polls, the case is transitioned to
        FAILED with an error message.

        WALLTIME detection: if ``SolverLog.error_message`` contains "walltime"
        or "TIME LIMIT" (case-insensitive), the case is transitioned to
        WALLTIME.

        Args:
            db: Open :class:`~hpc_sim.core.db.CaseDatabase` instance.
            ssh: Connected :class:`~hpc_sim.core.ssh.SSHExecutor`.
            adapter: Solver adapter whose ``parse_log`` is used.
            case_ids: Optional list to restrict which cases are polled.
                If ``None``, all SUBMITTED/RUNNING cases are polled.

        Returns:
            Mapping ``case_id -> action`` summarising what happened to each
            case (e.g. ``"updated"``, ``"stalled"``, ``"walltime"``,
            ``"no_log"``).
        """
        # Gather active cases
        active = db.list_cases(state=_ACTIVE_STATES)
        if case_ids is not None:
            keep = set(case_ids)
            active = [c for c in active if c["case_id"] in keep]

        actions: dict[str, str] = {}
        progress_updates: list[dict] = []

        for case in active:
            cid = case["case_id"]
            remote_dir = case.get("remote_dir") or ""

            # --- Fetch log tail via SSH ---
            log_text = self._fetch_log(ssh, adapter, remote_dir, cid)
            if log_text is None:
                self._time_history[cid].append(None)
                actions[cid] = "no_log"
                self._maybe_mark_stalled(db, cid, case)
                continue

            # --- Parse log ---
            solver_log = adapter.parse_log(log_text)
            latest = solver_log.latest_time
            self._time_history[cid].append(latest)

            # --- WALLTIME detection ---
            err = solver_log.error_message or ""
            if _is_walltime_error(err):
                current_state = db.get_state(cid)
                if current_state == CaseState.RUNNING:
                    db.update_state(cid, CaseState.WALLTIME,
                                    details={"error": err})
                    actions[cid] = "walltime"
                    logger.info("Case %s hit WALLTIME: %s", cid, err)
                    continue

            # --- Stall detection ---
            if self._is_stalled(cid):
                if self._try_mark_failed(db, cid, case, reason="stalled"):
                    actions[cid] = "stalled"
                    logger.warning("Case %s marked as stalled (FAILED)", cid)
                    continue

            # --- Normal progress update ---
            upd: dict = {"case_id": cid, "latest_time": latest or 0.0}

            # If currently SUBMITTED and we have time data, transition to RUNNING
            current_state = db.get_state(cid)
            if current_state == CaseState.SUBMITTED and latest is not None:
                upd["state"] = CaseState.RUNNING.value

            # If converged, will be handled after bulk update
            progress_updates.append(upd)
            actions[cid] = "updated"

            # Store residuals / convergence in results
            results: dict = {}
            if solver_log.residuals:
                results["residuals"] = {
                    k: v[-1] for k, v in solver_log.residuals.items() if v
                }
            if solver_log.latest_time is not None:
                results["latest_time"] = solver_log.latest_time
            if solver_log.converged is not None:
                results["converged"] = solver_log.converged
            if solver_log.clock_time_s is not None:
                results["clock_time_s"] = solver_log.clock_time_s
            if results:
                db.set_results(cid, results)

            # Transition to COMPLETED if solver reported convergence
            if solver_log.converged is True:
                current = db.get_state(cid)
                if current == CaseState.RUNNING:
                    db.update_state(cid, CaseState.COMPLETED,
                                    details={"source": "parse_log"})
                    actions[cid] = "completed"
                    logger.info("Case %s completed", cid)

        # Bulk progress update
        if progress_updates:
            db.bulk_update_progress(progress_updates)

        return actions

    # ------------------------------------------------------------------ #
    # Private helpers
    # ------------------------------------------------------------------ #

    def _fetch_log(
        self,
        ssh: "SSHExecutor",
        adapter: "SolverAdapter",
        remote_dir: str,
        case_id: str,
    ) -> Optional[str]:
        """Fetch the last N lines of the solver log from the remote."""
        if not remote_dir:
            logger.debug("Case %s: no remote_dir, skipping log fetch", case_id)
            return None

        solver_name = getattr(adapter, "solver", "").lower() or "solver"
        log_pattern = f"{remote_dir}/log.{solver_name}"

        try:
            result = ssh.run(
                f"tail -n {self.log_tail_lines} {log_pattern} 2>/dev/null "
                f"|| tail -n {self.log_tail_lines} {remote_dir}/log.* 2>/dev/null"
            )
            if result.returncode != 0 or not result.stdout.strip():
                logger.debug("Case %s: no log found at %s", case_id, log_pattern)
                return None
            return result.stdout
        except Exception as exc:
            logger.warning("Case %s: SSH log fetch failed: %s", case_id, exc)
            return None

    def _is_stalled(self, case_id: str) -> bool:
        """Return True if the last stall_threshold polls show no progress."""
        history = self._time_history[case_id]
        if len(history) < self.stall_threshold:
            return False
        recent = history[-self.stall_threshold:]
        # All None or all equal to the same value => stalled
        values = [t for t in recent if t is not None]
        if not values:
            return True
        return len(set(values)) == 1 and len(values) == len(recent)

    def _maybe_mark_stalled(
        self, db: "CaseDatabase", case_id: str, case: dict
    ) -> None:
        if self._is_stalled(case_id):
            self._try_mark_failed(db, case_id, case, reason="stalled (no log)")

    def _try_mark_failed(
        self, db: "CaseDatabase", case_id: str, case: dict, reason: str
    ) -> bool:
        current = db.get_state(case_id)
        if current in (CaseState.RUNNING, CaseState.SUBMITTED, CaseState.QUEUED):
            ok = db.update_state(
                case_id, CaseState.FAILED,
                details={"reason": reason},
                error_message=reason,
            )
            return ok
        return False


def _is_walltime_error(msg: str) -> bool:
    """Return True if the error message indicates a walltime kill."""
    lower = msg.lower()
    return "walltime" in lower or "time limit" in lower
