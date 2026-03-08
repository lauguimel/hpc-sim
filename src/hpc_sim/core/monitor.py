"""
Batch monitoring loop with convergence checking.

The :class:`Monitor` periodically checks all cases and handles:

* Walltime-stopped cases (automatic resubmission via ``Allcontinue``)
* Failed cases (log archiving, optional retry)
* Convergence detection from solver logs

:class:`ConvergenceChecker` parses OpenFOAM log residuals to determine
whether a simulation has converged.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Callable, Optional

from typing import TYPE_CHECKING

from .case import Case, CaseBatch, CaseStatus
from .config import HPCConfig
from .pbs import JobState

if TYPE_CHECKING:
    from .db import CaseDatabase


@dataclass
class ConvergenceMetrics:
    """Residual convergence data for a simulation.

    Attributes:
        times: List of time values parsed from the log.
        residuals: Mapping ``field_name -> list[float]``.
        is_converged: Whether convergence criteria are met.
        message: Human-readable summary.
    """
    times: list[float] = field(default_factory=list)
    residuals: dict[str, list[float]] = field(default_factory=dict)
    is_converged: bool = False
    message: str = ""


class ConvergenceChecker:
    """Check simulation convergence from solver log residuals.

    Args:
        threshold: Maximum initial residual for convergence.
        window: Number of consecutive time steps that must be below threshold.
        fields: Field names to check (default: ``["Ux", "Uy", "p", "T"]``).
    """

    def __init__(
        self,
        threshold: float = 1e-6,
        window: int = 5,
        fields: Optional[list[str]] = None,
    ) -> None:
        self.threshold = threshold
        self.window = window
        self.fields = fields or ["Ux", "Uy", "p", "T"]

    def parse_log(self, log_content: str) -> ConvergenceMetrics:
        """Parse residuals from OpenFOAM log content.

        Extracts ``Time = ...`` and
        ``Solving for <field>, Initial residual = ...`` lines.

        Args:
            log_content: Raw log text.

        Returns:
            :class:`ConvergenceMetrics` with parsed data.
        """
        metrics = ConvergenceMetrics()
        current_time = None
        time_residuals: dict[str, float] = {}

        for line in log_content.splitlines():
            tm = re.search(r"Time = ([\d.eE+-]+)", line)
            if tm:
                if current_time is not None and time_residuals:
                    metrics.times.append(current_time)
                    for fld, val in time_residuals.items():
                        metrics.residuals.setdefault(fld, []).append(val)
                current_time = float(tm.group(1))
                time_residuals = {}

            rm = re.search(
                r"Solving for (\w+),.*Initial residual = ([\d.eE+-]+)", line
            )
            if rm and current_time is not None:
                time_residuals[rm.group(1)] = float(rm.group(2))

        # Last time step
        if current_time is not None and time_residuals:
            metrics.times.append(current_time)
            for fld, val in time_residuals.items():
                metrics.residuals.setdefault(fld, []).append(val)

        return metrics

    def check(self, metrics: ConvergenceMetrics) -> bool:
        """Evaluate convergence on parsed metrics.

        Updates ``metrics.is_converged`` and ``metrics.message`` in place.

        Returns:
            ``True`` if converged.
        """
        if len(metrics.times) < self.window:
            metrics.message = f"Not enough data ({len(metrics.times)}/{self.window})"
            return False

        unconverged = []
        for fld in self.fields:
            if fld not in metrics.residuals:
                continue
            vals = metrics.residuals[fld]
            if len(vals) < self.window:
                unconverged.append(fld)
                continue
            if not all(v < self.threshold for v in vals[-self.window:]):
                unconverged.append(fld)

        metrics.is_converged = len(unconverged) == 0
        if metrics.is_converged:
            metrics.message = f"Converged at t={metrics.times[-self.window]:.4f}"
        else:
            metrics.message = f"Not converged: {', '.join(unconverged)}"
        return metrics.is_converged

    def check_case(self, case: Case, n_lines: int = 5000) -> ConvergenceMetrics:
        """Fetch log from HPC and check convergence for a single case."""
        log = case.get_log_tail(n_lines=n_lines)
        metrics = self.parse_log(log)
        self.check(metrics)
        return metrics


class Monitor:
    """Monitoring loop for a batch of cases.

    Periodically checks case status and optionally auto-continues
    walltime-stopped simulations.

    Args:
        batch: :class:`CaseBatch` to monitor.
        auto_continue: Automatically resubmit walltime-stopped cases.
        max_retries: Maximum resubmission attempts per case.
        callback: Optional callable invoked each iteration with ``(Monitor,)``.

    Example::

        batch = CaseBatch(config)
        batch.add_cases([...])
        monitor = Monitor(batch, auto_continue=True)
        monitor.run(max_iterations=10)
    """

    BATCH_SIZE: int = 50

    def __init__(
        self,
        batch: CaseBatch,
        auto_continue: bool = False,
        max_retries: int = 3,
        callback: Optional[Callable[..., Any]] = None,
        db: Optional[CaseDatabase] = None,
    ) -> None:
        self.batch = batch
        self.auto_continue = auto_continue
        self.max_retries = max_retries
        self.callback = callback
        self.db = db or getattr(batch, "db", None)
        self.retry_counts: dict[str, int] = {}

    def run(
        self,
        interval: Optional[int] = None,
        max_iterations: Optional[int] = None,
    ) -> list[dict[str, Any]]:
        """Start the monitoring loop.

        Args:
            interval: Seconds between checks (default: ``config.check_interval``).
            max_iterations: Stop after this many iterations (``None`` = infinite).

        Returns:
            Final summary table (list of dicts).
        """
        interval = interval or self.batch.config.check_interval
        iteration = 0

        print("=" * 72)
        print("MONITOR STARTED")
        print(f"Cases: {len(self.batch.cases)} | "
              f"Interval: {interval}s | "
              f"Auto-continue: {self.auto_continue}")
        print("=" * 72)

        try:
            while True:
                iteration += 1
                if max_iterations and iteration > max_iterations:
                    break

                ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                print(f"\n[{ts}] Iteration #{iteration}")
                print("-" * 72)

                all_done = True
                for case in self.batch.cases:
                    info = case.check()

                    if info.is_complete:
                        print(f"  [done]    {case.name}")
                        continue

                    all_done = False

                    if info.status == CaseStatus.STOPPED_WALLTIME:
                        print(f"  [stopped] {case.name} ({info.progress:.1f}%)")
                        if self.auto_continue:
                            retries = self.retry_counts.get(case.name, 0)
                            if retries < self.max_retries:
                                case.continue_sim()
                                self.retry_counts[case.name] = retries + 1
                                print(f"            -> resubmitted "
                                      f"(attempt {retries + 1}/{self.max_retries})")
                            else:
                                print(f"            -> max retries reached")

                    elif info.status == CaseStatus.FAILED:
                        print(f"  [FAILED]  {case.name}: {info.message}")

                    else:
                        print(f"  [{info.status.value:8s}] {case.name}: "
                              f"{info.message}")

                if self.callback:
                    self.callback(self)

                if all_done:
                    print("\nAll cases completed.")
                    break

                time.sleep(interval)

        except KeyboardInterrupt:
            print("\nMonitoring interrupted.")

        return self.batch.summary_table()
