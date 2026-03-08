"""
hpc-sim Trame dashboard — entry point.

Usage:
    python app/main.py --config config.json --db cases.db

Layout:
    Left panel  : case list + controls
    Right panel : 3D viewer (VTK) or convergence plot
    Bottom bar  : status / progress
"""

from __future__ import annotations

import argparse
from pathlib import Path

from trame.app import get_server
from trame.ui.vuetify3 import SinglePageWithDrawerLayout
from trame.widgets import vuetify3 as v3
from trame.widgets import vtk as vtkw

from hpc_sim.core.config import HPCConfig
from app.engine import Engine
from app.views.cases import CasesView
from app.views.viewer import ViewerView
from app.views.files import FilesView


def create_app(config: HPCConfig, db_path: Path):
    server = get_server(client_type="vue3")
    state, ctrl = server.state, server.controller

    engine = Engine(config=config, db_path=db_path)

    # ── Shared state ──────────────────────────────────────────────────────
    state.active_tab = "cases"          # "cases" | "viewer" | "files"
    state.active_case_id = None
    state.active_field = "p"
    state.available_times = []
    state.available_fields = []
    state.loading = False
    state.status_msg = "Ready"

    # ── Controllers ───────────────────────────────────────────────────────
    @ctrl.set("select_case")
    def select_case(case_id: str):
        state.loading = True
        state.status_msg = f"Loading case {case_id}..."
        engine.load_case(case_id)
        state.active_case_id = case_id
        state.available_times = engine.available_times
        state.loading = False
        state.status_msg = f"Case {case_id} loaded — {len(engine.available_times)} timesteps"

    @ctrl.set("load_timestep")
    def load_timestep(time: float):
        state.loading = True
        state.status_msg = f"Fetching t={time}..."
        ok = engine.load_timestep(time, field=state.active_field)
        state.available_fields = engine.available_fields
        state.loading = False
        state.status_msg = "Ready" if ok else "Failed to load timestep"
        if ok:
            ctrl.view_update()

    # ── Layout ────────────────────────────────────────────────────────────
    with SinglePageWithDrawerLayout(server, full_height=True) as layout:
        layout.title.set_text("hpc-sim")

        # Toolbar
        with layout.toolbar:
            v3.VSpacer()
            v3.VProgressLinear(
                indeterminate=("loading",),
                color="primary",
                style="max-width: 200px",
            )
            v3.VBtn(
                icon="mdi-refresh",
                click=lambda: state.flush(),
                flat=True,
            )

        # Left drawer — navigation
        with layout.drawer as drawer:
            drawer.width = 300
            with v3.VList(density="compact"):
                v3.VListItem(
                    title="Cases",
                    prepend_icon="mdi-table",
                    active=("active_tab === 'cases'",),
                    click="active_tab = 'cases'",
                )
                v3.VListItem(
                    title="3D Viewer",
                    prepend_icon="mdi-cube-outline",
                    active=("active_tab === 'viewer'",),
                    click="active_tab = 'viewer'",
                    disabled=("active_case_id === null",),
                )
                v3.VListItem(
                    title="Files",
                    prepend_icon="mdi-folder-sync",
                    active=("active_tab === 'files'",),
                    click="active_tab = 'files'",
                    disabled=("active_case_id === null",),
                )

            v3.VDivider()

            # Case info if one is selected
            with v3.VListItem(v_if="active_case_id"):
                v3.VListItemTitle(v_text="active_case_id")
                v3.VListItemSubtitle(
                    v_text="`${available_times.length} timesteps`"
                )

        # Main content — tab-based
        with layout.content:
            # Cases tab
            with v3.VContainer(v_if="active_tab === 'cases'", fluid=True):
                CasesView(engine=engine, ctrl=ctrl, state=state).build()

            # Viewer tab
            with v3.VContainer(
                v_if="active_tab === 'viewer'",
                fluid=True,
                style="height: calc(100vh - 64px); padding: 0;",
            ):
                ViewerView(engine=engine, ctrl=ctrl, state=state).build()

            # Files tab
            with v3.VContainer(v_if="active_tab === 'files'", fluid=True):
                FilesView(engine=engine, ctrl=ctrl, state=state).build()

        # Status bar
        with layout.footer:
            v3.VProgressLinear(
                v_if="loading",
                indeterminate=True,
                color="primary",
                height=3,
            )
            v3.VChip(
                v_text="status_msg",
                size="small",
                variant="text",
            )

    return server


def main():
    parser = argparse.ArgumentParser(description="hpc-sim dashboard")
    parser.add_argument("--config", default="configs/aqua.yaml", help="HPC profile (YAML or JSON)")
    parser.add_argument("--db", default="cases.db", help="SQLite database path")
    parser.add_argument("--port", type=int, default=8080)
    args = parser.parse_args()

    config = HPCConfig.load(args.config) if Path(args.config).exists() else HPCConfig()
    db_path = Path(args.db)

    server = create_app(config=config, db_path=db_path)
    server.start(port=args.port, open_browser=True)


if __name__ == "__main__":
    main()
