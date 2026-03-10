"""
hpc-sim Trame dashboard — entry point.

Usage:
    python app/main.py --config config.json --db cases.db

Layout:
    Home view   : project cards with KPI chips
    Cases view  : per-project case table with group filter + action bar
    Right drawer: 3D viewer / convergence / files / stats (opens from cases)
    Left drawer : HPC settings (host, user, profile)
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

# Ensure project root is on sys.path so `from app.xxx` imports work
# when running `python app/main.py` directly (without PYTHONPATH).
_PROJECT_ROOT = str(Path(__file__).resolve().parent.parent)
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from trame.app import get_server
from trame.ui.vuetify3 import SinglePageLayout
from trame.widgets import vuetify3 as v3
from trame.widgets import html as tw_html
from trame.widgets import client as trame_client

from hpc_sim.core.config import HPCConfig
from app.engine import Engine
from app.views.home import HomeView
from app.views.cases import CasesView
from app.views.drawer import DrawerView
from app.views.viewer import ViewerView

# Vuetify 3 theme configuration
VUETIFY_CONFIG = {
    "theme": {
        "defaultTheme": "hpcDark",
        "themes": {
            "hpcDark": {
                "dark": True,
                "colors": {
                    "background": "#0f1117",
                    "surface": "#1a1d27",
                    "surface-variant": "#232736",
                    "primary": "#42a5f5",
                    "secondary": "#7c4dff",
                    "success": "#66bb6a",
                    "info": "#29b6f6",
                    "warning": "#ffa726",
                    "error": "#ef5350",
                    "on-background": "#ffffffde",
                    "on-surface": "#ffffffde",
                    "on-primary": "#ffffff",
                },
            }
        },
    }
}

# Minimal extra CSS (only for custom classes, not theme colors)
_EXTRA_CSS = """
@keyframes pulse { 0%,100%{opacity:1} 50%{opacity:.4} }
.chip-running { animation: pulse 2s infinite; }
.action-bar {
  position: fixed; bottom: 0; left: 0; width: 100%;
  border-top: 1px solid rgba(66, 165, 245, 0.3);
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
    # Right drawer (case detail — kept for backward compat with drawer.py)
    state.drawer_open = False
    state.drawer_mode = None
    state.drawer_case_id = None
    state.drawer_convergence_img = ""
    state.drawer_files = []
    state.drawer_stats = []
    # Left drawer (settings)
    state.settings_open = False
    state.hpc_host = config.hpc_host or ""
    state.hpc_username = config.username or ""
    state.hpc_remote_base = config.remote_base_dir or ""
    state.hpc_config_path = str(db_path.parent / "configs" / "aqua.yaml")
    # Viewer
    state.active_case_id = None
    state.active_field = "p"
    state.active_time = None
    state.available_times = []
    state.available_fields = []
    # Unified cases table — expand panels
    state.expanded_case_id = None        # case_id of open inline panel
    state.expanded_tab = "overview"      # active tab: overview|convergence|results|files|log
    state.pending_expand = ""            # JS→server trigger: "case_id:tab"
    state.panel_overview = []            # [{key, value}] params + metadata
    state.panel_convergence_img = ""     # base64 PNG
    state.panel_results = []             # [{key, value}] results stats
    state.panel_files = []               # [{path, local, remote}]
    state.panel_log = ""                 # solver log text (last 200 lines)
    # Selection + contextual actions
    state.selected_case_ids = []
    state.action_bar_actions = []        # ["submit", "poll", "download", ...]
    state.pending_case_action = ""       # JS→server: "action:case_id"
    # Filters
    state.active_group_filter = None
    state.cases_search = ""
    # UI
    state.loading = False
    state.status_msg = "Ready"
    state.offline = engine.offline
    state.import_manifest_path = ""
    state.new_sweep_yaml_path = ""
    # Download progress
    state.download_progress = 0          # 0-100
    state.download_msg = ""
    # 3D viewer dialog
    state.viewer_open = False
    # Convergence overlay dialog
    state.overlay_open = False
    state.overlay_convergence_img = ""

    # ── Views ─────────────────────────────────────────────────────────────
    home_view   = HomeView(engine=engine, ctrl=ctrl, state=state)
    drawer_view = DrawerView(engine=engine, ctrl=ctrl, state=state)
    viewer_view = ViewerView(engine=engine, ctrl=ctrl, state=state)
    cases_view  = CasesView(engine=engine, ctrl=ctrl, state=state, drawer=drawer_view)

    # ── Controllers ───────────────────────────────────────────────────────
    @ctrl.set("open_drawer_viewer")
    def open_drawer_viewer(case_id: str):
        engine.load_case(case_id)
        state.active_case_id = case_id
        state.available_times = engine.available_times
        state.available_fields = engine.available_fields
        state.viewer_open = True

    @ctrl.set("open_drawer_convergence")
    def open_drawer_convergence(case_id: str):
        drawer_view.open_convergence(case_id)

    @ctrl.set("open_drawer_files")
    def open_drawer_files(case_id: str):
        drawer_view.open_files(case_id)

    @ctrl.set("open_drawer_stats")
    def open_drawer_stats(case_id: str):
        drawer_view.open_stats(case_id)

    @ctrl.set("refresh_home")
    def refresh_home():
        """Re-read projects from DB and refresh home view."""
        state.status_msg = "Refreshing..."
        state.loading = True
        state.loading = False
        state.status_msg = "Ready"

    # ── Layout ────────────────────────────────────────────────────────────
    with SinglePageLayout(
        server, full_height=True, vuetify_config=VUETIFY_CONFIG,
    ) as layout:
        # Inject minimal extra CSS
        trame_client.Style(_EXTRA_CSS)

        # ── Toolbar (clean, minimal) ──────────────────────────────────
        with layout.toolbar as toolbar:
            toolbar.color = "surface"
            toolbar.elevation = 1
            # Hamburger icon opens settings dialog
            layout.icon.click = "settings_open = !settings_open"
            layout.title.set_text("hpc-sim")
            layout.title.style = "font-weight: 700;"
            v3.VSpacer()
            v3.VChip(
                "Offline",
                v_if="offline",
                color="warning",
                size="small",
                variant="tonal",
                prepend_icon="mdi-wifi-off",
            )

        # ── Main content ────────────────────────────────────────────
        with layout.content:
            # ── Settings dialog (replaces left VNavigationDrawer) ────
            with v3.VDialog(
                v_model=("settings_open", False),
                max_width=500,
            ):
                with v3.VCard():
                    with v3.VCardTitle(
                        style="display: flex; align-items: center; padding: 12px 16px;",
                    ):
                        v3.VIcon("mdi-cog", classes="mr-2")
                        v3.VToolbarTitle("HPC Settings", style="font-weight: 600;")
                        v3.VSpacer()
                        v3.VBtn(
                            icon="mdi-close",
                            variant="text",
                            size="small",
                            click="settings_open = false",
                        )
                    v3.VDivider()
                    with v3.VCardText():
                        with v3.VList(density="compact"):
                            v3.VListSubheader("HPC Connection")
                            with v3.VListItem():
                                v3.VTextField(
                                    v_model=("hpc_host", ""),
                                    label="Host",
                                    prepend_inner_icon="mdi-server",
                                    density="compact",
                                    hide_details=True,
                                    readonly=True,
                                )
                            with v3.VListItem():
                                v3.VTextField(
                                    v_model=("hpc_username", ""),
                                    label="Username",
                                    prepend_inner_icon="mdi-account",
                                    density="compact",
                                    hide_details=True,
                                    readonly=True,
                                )
                            with v3.VListItem():
                                v3.VTextField(
                                    v_model=("hpc_remote_base", ""),
                                    label="Remote base dir",
                                    prepend_inner_icon="mdi-folder-network",
                                    density="compact",
                                    hide_details=True,
                                    readonly=True,
                                )
                            v3.VDivider(classes="my-2")
                            v3.VListSubheader("Profile")
                            with v3.VListItem():
                                v3.VTextField(
                                    v_model=("hpc_config_path", ""),
                                    label="Config file",
                                    prepend_inner_icon="mdi-file-cog",
                                    density="compact",
                                    hide_details=True,
                                    readonly=True,
                                )
                            v3.VDivider(classes="my-2")
                            v3.VListSubheader("Status")
                            with v3.VListItem():
                                v3.VChip(
                                    v_if="offline",
                                    text="Offline — SSH unreachable",
                                    color="warning",
                                    size="small",
                                    variant="tonal",
                                    prepend_icon="mdi-wifi-off",
                                )
                                v3.VChip(
                                    v_if="!offline",
                                    text="Connected",
                                    color="success",
                                    size="small",
                                    variant="tonal",
                                    prepend_icon="mdi-check-circle",
                                )
                    with v3.VCardActions():
                        v3.VSpacer()
                        v3.VBtn(
                            "Close",
                            variant="text",
                            click="settings_open = false",
                        )

            # ── Case detail dialog (replaces right VNavigationDrawer) ─
            with v3.VDialog(
                v_model=("drawer_open", False),
                max_width="50%",
                scrollable=True,
            ):
                drawer_view.build()

            # ── 3D Viewer dialog (fullscreen) ──────────────────────────
            with v3.VDialog(
                v_model=("viewer_open", False),
                fullscreen=True,
            ):
                with v3.VCard(style="height: 100vh;"):
                    with v3.VToolbar(density="compact", color="surface"):
                        v3.VBtn(
                            icon="mdi-close",
                            variant="text",
                            click="viewer_open = false",
                        )
                        v3.VToolbarTitle(
                            v_text="'3D Viewer — ' + (active_case_id || '')",
                            style="font-size: 0.95rem;",
                        )
                    with v3.VCardText(style="padding: 0; height: calc(100vh - 48px);"):
                        viewer_view.build()
            # ── Convergence overlay dialog ──────────────────────────────
            with v3.VDialog(
                v_model=("overlay_open", False),
                max_width="70%",
            ):
                with v3.VCard():
                    with v3.VCardTitle(
                        style="display: flex; align-items: center; padding: 12px 16px;",
                    ):
                        v3.VIcon("mdi-chart-multiple", classes="mr-2")
                        tw_html.Span("Convergence comparison")
                        v3.VSpacer()
                        v3.VBtn(
                            icon="mdi-close",
                            variant="text",
                            size="small",
                            click="overlay_open = false",
                        )
                    v3.VDivider()
                    with v3.VCardText(style="text-align: center;"):
                        v3.VAlert(
                            text="No residuals available.",
                            type="warning",
                            variant="tonal",
                            density="compact",
                            v_if="!overlay_convergence_img",
                        )
                        tw_html.Img(
                            v_if="overlay_convergence_img",
                            src=("overlay_convergence_img",),
                            style="max-width: 100%; border-radius: 4px;",
                        )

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

        # Status bar
        with layout.footer:
            with tw_html.Div(style="width: 100%;"):
                v3.VProgressLinear(
                    v_if="download_progress > 0",
                    model_value=("download_progress",),
                    color="primary",
                    height=4,
                    style="margin-bottom: 4px;",
                )
                with tw_html.Div(style="display: flex; align-items: center; gap: 8px;"):
                    v3.VChip(
                        v_text="status_msg",
                        size="small",
                        variant="text",
                    )
                    v3.VChip(
                        v_if="download_msg",
                        v_text="download_msg",
                        size="small",
                        variant="tonal",
                        color="info",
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
