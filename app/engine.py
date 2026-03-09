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
from hpc_sim.core.pbs import PBSManager, SlurmManager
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

        # Graceful offline mode: dashboard works without SSH
        self.offline = False
        self.ssh: Optional[SSHExecutor] = None
        self.fetcher: Optional[LazyFetcher] = None
        self._inv_builder: Optional[CaseInventoryBuilder] = None
        try:
            if not config.hpc_host or not config.username:
                raise ConnectionError("No HPC host or username configured")
            self.ssh = SSHExecutor(
                host=config.hpc_host,
                username=config.username,
            )
            # Test SSH connectivity with a quick command
            self.ssh.run("echo ok", timeout=5)
            self.fetcher = LazyFetcher(
                ssh=self.ssh,
                solver=self.solver,
                config=config,
            )
            self._inv_builder = CaseInventoryBuilder(self.ssh, self.solver)
        except Exception:
            self.offline = True
            self.ssh = None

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

    def _require_ssh(self, action: str = "This action") -> None:
        """Raise if SSH is not available."""
        if self.offline:
            raise ConnectionError(f"{action} requires SSH (currently offline)")

    def get_inventory(self, case_id: str) -> CaseInventory:
        self._require_ssh("File inventory")
        row = self.db.get_case(case_id)
        return self._inv_builder.build(
            case_id=case_id,
            local_dir=Path(row["local_dir"]) if row.get("local_dir") else None,
            remote_dir=row["remote_dir"],
        )

    # ── Viewer ───────────────────────────────────────────────────────────

    def load_case(self, case_id: str) -> None:
        """Select a case and populate available timesteps from remote."""
        self._require_ssh("Load case")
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

    def import_project(self, manifest_path: str) -> int:
        """Import cases from an hpc-sim native JSON manifest.

        Args:
            manifest_path: Path to the manifest JSON file.

        Returns:
            Number of cases imported.
        """
        from hpc_sim.importer import ProjectImporter
        importer = ProjectImporter(self.db)
        case_ids = importer.from_hpc_manifest(Path(manifest_path))
        return len(case_ids)

    def get_project_summary(self) -> list[dict]:
        """Return project summaries with per-state case counts.

        Returns:
            List of dicts with ``project_id``, ``name``, ``profile_path``,
            and ``counts`` (mapping state -> count, plus ``total``).
        """
        return self.db.get_project_summary()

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
        self._require_ssh("Poll convergence")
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

    # ── Scheduler ────────────────────────────────────────────────────────

    def get_scheduler(self) -> PBSManager | SlurmManager:
        """Return the appropriate scheduler manager based on config.

        Returns:
            :class:`SlurmManager` when ``config.scheduler.type == "slurm"``,
            otherwise :class:`PBSManager`.
        """
        self._require_ssh("Scheduler")
        if self.config.scheduler.type == "slurm":
            return SlurmManager(self.ssh)
        return PBSManager(self.ssh)

    # ── UI helpers ───────────────────────────────────────────────────────

    def get_contextual_actions(self, case_ids: list[str]) -> list[str]:
        """Return list of valid action names for the given selection.

        Args:
            case_ids: List of case IDs in the selection.

        Returns:
            List of action name strings relevant to the current states.
        """
        states: set[str] = set()
        for cid in case_ids:
            if not cid:
                continue
            row = self.db.get_case(cid)
            if row:
                states.add(row["state"])
        actions: list[str] = []
        if "created" in states:
            actions.extend(["submit"])
        if "running" in states:
            actions.extend(["poll", "cancel"])
        if "completed" in states or "downloaded" in states:
            actions.extend(["download", "export"])
        if "failed" in states:
            actions.extend(["retry", "inspect_log"])
        return actions

    def open_drawer_viewer(self, case_id: str) -> None:
        """Select a case for the drawer 3D viewer.

        Args:
            case_id: Case to visualise.
        """
        self.active_case_id = case_id
        # Populate available_times via fetcher if SSH available
        try:
            self.available_times = self.fetcher.list_remote_times(case_id)
        except Exception:
            self.available_times = []

    def open_drawer_convergence(self, case_id: str) -> None:
        """Select a case for the drawer convergence plot.

        Args:
            case_id: Case whose residuals to display.
        """
        self.active_case_id = case_id
        # Load residuals from DB results field — caller reads engine.active_case_id
        row = self.db.get_case(case_id)
        if row:
            self.available_fields = list(
                (row.get("results") or {}).keys()
            )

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
