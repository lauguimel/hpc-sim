"""
hpc-sim Trame dashboard — entry point.

Usage:
    python app/main.py --config config.json --db cases.db

Layout:
    Home view   : project cards with KPI chips
    Cases view  : per-project case table with group filter + action bar
    Right drawer: 3D viewer / convergence / files / stats
"""

from __future__ import annotations

import argparse
from pathlib import Path

from trame.app import get_server
from trame.ui.vuetify3 import SinglePageLayout
from trame.widgets import vuetify3 as v3
from trame.widgets import client as trame_client

from hpc_sim.core.config import HPCConfig
from app.engine import Engine
from app.views.home import HomeView
from app.views.cases import CasesView
from app.views.drawer import DrawerView

# Dark-theme CSS injected at page load
_DARK_CSS = """
body, .v-application { background: #0f1117 !important; color: #e0e0e0; }
.v-card { background: #1a1d27 !important; }
.v-data-table { background: #1a1d27 !important; }
.v-navigation-drawer { background: #1a1d27 !important; }
@keyframes pulse { 0%,100%{opacity:1} 50%{opacity:.4} }
.chip-running { animation: pulse 2s infinite; }
.action-bar {
  position: fixed; bottom: 0; left: 0; width: 100%;
  background: #1a1d27; border-top: 1px solid #2196f3;
  z-index: 200; padding: 8px 16px;
}
"""


def create_app(config: HPCConfig, db_path: Path):
    server = get_server(client_type="vue3")
    state, ctrl = server.state, server.controller

    engine = Engine(config=config, db_path=db_path)

    # ── Shared state ──────────────────────────────────────────────────────
    state.active_view = "home"          # "home" | "project"
    state.active_project_id = None
    state.drawer_open = False
    state.drawer_mode = None            # "viewer" | "convergence" | "files" | "stats"
    state.drawer_case_id = None
    state.drawer_convergence_img = ""
    state.drawer_files = []
    state.drawer_stats = []
    state.active_case_id = None
    state.active_field = "p"
    state.active_time = None
    state.available_times = []
    state.available_fields = []
    state.loading = False
    state.status_msg = "Ready"
    state.import_manifest_path = ""
    state.new_sweep_yaml_path = ""

    # ── Views ─────────────────────────────────────────────────────────────
    home_view   = HomeView(engine=engine, ctrl=ctrl, state=state)
    cases_view  = CasesView(engine=engine, ctrl=ctrl, state=state)
    drawer_view = DrawerView(engine=engine, ctrl=ctrl, state=state)

    # ── Controllers ───────────────────────────────────────────────────────
    @ctrl.set("open_drawer_viewer")
    def open_drawer_viewer(case_id: str):
        drawer_view.open_viewer(case_id)

    @ctrl.set("open_drawer_convergence")
    def open_drawer_convergence(case_id: str):
        drawer_view.open_convergence(case_id)

    @ctrl.set("open_drawer_files")
    def open_drawer_files(case_id: str):
        drawer_view.open_files(case_id)

    @ctrl.set("open_drawer_stats")
    def open_drawer_stats(case_id: str):
        drawer_view.open_stats(case_id)

    @ctrl.set("refresh_cases")
    def refresh_cases():
        state.cases_data = cases_view._get_rows()

    # ── Layout ────────────────────────────────────────────────────────────
    with SinglePageLayout(server, full_height=True) as layout:
        layout.title.set_text("hpc-sim")

        # Inject dark-theme CSS
        trame_client.Style(_DARK_CSS)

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
                click=refresh_cases,
                flat=True,
            )

        # Main content — view router
        with layout.content:
            with v3.VContainer(
                v_if="active_view === 'home'",
                fluid=True,
                style="padding: 24px;",
            ):
                home_view.build()

            with v3.VContainer(
                v_if="active_view === 'project'",
                fluid=True,
                style="padding: 16px; padding-bottom: 80px;",
            ):
                cases_view.build()

            # Right-side drawer (rendered once, always present)
            drawer_view.build()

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
