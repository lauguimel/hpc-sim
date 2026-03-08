"""
Application engine — shared state for the Trame dashboard.

Holds the SSH connection, fetcher, DB, and currently loaded mesh/fields.
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional

import pyvista as pv

from hpc_sim.core.config import HPCConfig
from hpc_sim.core.db import CaseDatabase
from hpc_sim.core.ssh import SSHExecutor
from hpc_sim.convergence import ConvergenceMonitor
from hpc_sim.exporter import ResultExporter
from hpc_sim.inventory import CaseInventory, CaseInventoryBuilder
from hpc_sim.lazy_fetch import LazyFetcher
from hpc_sim.solvers.openfoam import OpenFOAMAdapter
from hpc_sim.sweep import SweepGenerator


class Engine:
    """Singleton-like application engine shared across all Trame views."""

    def __init__(self, config: HPCConfig, db_path: Path):
        self.config = config
        self.db = CaseDatabase(str(db_path))
        self.solver = OpenFOAMAdapter(
            apptainer_wrapper=config.apptainer_wrapper
        )
        self.ssh = SSHExecutor(
            host=config.hpc_host,
            username=config.username,
        )
        self.fetcher = LazyFetcher(
            ssh=self.ssh,
            solver=self.solver,
            config=config,
        )
        self._inv_builder = CaseInventoryBuilder(self.ssh, self.solver)

        # Currently loaded visualisation state
        self.active_case_id: Optional[str] = None
        self.active_time: Optional[float] = None
        self.active_field: str = "p"
        self.mesh: Optional[pv.DataSet] = None
        self.available_times: list[float] = []
        self.available_fields: list[str] = []

    # ── Cases ────────────────────────────────────────────────────────────

    def get_all_cases(self) -> list[dict]:
        """Return all cases from DB as list of dicts for the table."""
        return self.db.get_all_cases()

    def get_inventory(self, case_id: str) -> CaseInventory:
        row = self.db.get_case(case_id)
        return self._inv_builder.build(
            case_id=case_id,
            local_dir=Path(row["local_dir"]) if row.get("local_dir") else None,
            remote_dir=row["remote_dir"],
        )

    # ── Viewer ───────────────────────────────────────────────────────────

    def load_case(self, case_id: str) -> None:
        """Select a case and populate available timesteps from remote."""
        self.active_case_id = case_id
        self.active_time = None
        self.mesh = None
        self.available_times = self.fetcher.list_remote_times(case_id)
        if self.available_times:
            self.active_time = self.available_times[-1]  # latest by default

    def load_timestep(self, time: float, field: Optional[str] = None) -> bool:
        """Download timestep if needed, load VTK into pyvista mesh."""
        if self.active_case_id is None:
            return False

        self.active_time = time
        if field:
            self.active_field = field

        # Refresh available fields from remote
        self.available_fields = self.fetcher.list_remote_fields(
            self.active_case_id, time
        )

        # Lazy download
        result = self.fetcher.fetch_timestep(
            self.active_case_id, time, fields=[self.active_field]
        )
        if not result.ok:
            return False

        # Load into PyVista
        vtk_path = self._find_vtk(result.local_path, time)
        if vtk_path and vtk_path.exists():
            self.mesh = pv.read(str(vtk_path))
        else:
            # Fallback: read OpenFOAM case directly with PyVista
            foam_file = self._find_foam_file(result.local_path)
            if foam_file:
                reader = pv.OpenFOAMReader(str(foam_file))
                reader.set_active_time_value(time)
                self.mesh = reader.read()

        return self.mesh is not None

    # ── Sweep / Export ───────────────────────────────────────────────────

    def launch_sweep(self, yaml_path: str) -> int:
        """Generate cases from a YAML sweep config and insert them into DB.

        Args:
            yaml_path: Path to the YAML sweep configuration file.

        Returns:
            Number of cases generated.
        """
        gen = SweepGenerator(yaml_path, self.db)
        case_ids = gen.generate()
        return len(case_ids)

    def poll_convergence(self, case_ids: Optional[list[str]] = None) -> dict[str, str]:
        """Poll active cases and update convergence state in DB.

        Args:
            case_ids: Optional list of case IDs to restrict polling.

        Returns:
            Mapping case_id -> action string (e.g. "updated", "no_log").
        """
        monitor = ConvergenceMonitor()
        return monitor.poll(self.db, self.ssh, self.solver, case_ids=case_ids)

    def export_results(self, output_path: str, format: str = "csv") -> Path:
        """Export all case results to a file.

        Args:
            output_path: Destination file path.
            format: "csv" or "parquet".

        Returns:
            Path to the written file.
        """
        exporter = ResultExporter(self.db)
        if format == "parquet":
            return exporter.to_parquet(output_path)
        return exporter.to_csv(output_path)

    # ── Helpers ──────────────────────────────────────────────────────────

    def _find_vtk(self, case_dir: Optional[Path], time: float) -> Optional[Path]:
        if not case_dir:
            return None
        return self.solver.vtk_path(case_dir, time)

    def _find_foam_file(self, case_dir: Optional[Path]) -> Optional[Path]:
        """Find the .foam sentinel file for PyVista's OpenFOAM reader."""
        if not case_dir:
            return None
        foams = list(case_dir.glob("*.foam"))
        if foams:
            return foams[0]
        # Create one if missing (PyVista needs it)
        foam_file = case_dir / f"{case_dir.name}.foam"
        foam_file.touch()
        return foam_file
