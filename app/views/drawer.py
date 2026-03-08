"""
Right-side drawer view — 3D viewer, convergence plot, file list, stats.

The drawer slides in from the right and its content is driven by
``state.drawer_mode``:

  "viewer"      → PyVista VTK render widget + field / timestep selectors
  "convergence" → matplotlib residuals plot (base64 PNG image)
  "files"       → simple local / remote file list
  "stats"       → results key/value table
"""

from __future__ import annotations

import base64
import io
from typing import TYPE_CHECKING

from trame.widgets import vuetify3 as v3

if TYPE_CHECKING:
    from app.engine import Engine


class DrawerView:
    """Right-side navigation drawer."""

    def __init__(self, engine: "Engine", ctrl, state):
        self.engine = engine
        self.ctrl = ctrl
        self.state = state

    def build(self) -> None:
        # Initialise drawer state
        self.state.drawer_open = False
        self.state.drawer_mode = None    # "viewer" | "convergence" | "files" | "stats"
        self.state.drawer_case_id = None
        self.state.drawer_convergence_img = ""  # base64 PNG

        with v3.VNavigationDrawer(
            v_model=("drawer_open", False),
            location="end",
            width="40%",
            temporary=True,
            style="background: #1a1d27;",
        ):
            # ── Header ────────────────────────────────────────────────────
            with v3.VCardTitle(
                style="display: flex; align-items: center; border-bottom: 1px solid #2196f3; padding: 12px 16px;"
            ):
                v3.Html(
                    tag="span",
                    v_text="drawer_case_id || 'Detail'",
                    style="flex: 1; font-size: 1rem;",
                )
                v3.VBtn(
                    icon="mdi-close",
                    variant="text",
                    size="small",
                    click="drawer_open = false",
                )

            # ── Mode: viewer ───────────────────────────────────────────────
            with v3.VContainer(
                v_if="drawer_mode === 'viewer'",
                fluid=True,
                style="padding: 12px;",
            ):
                v3.VSelect(
                    label="Timestep",
                    items=("available_times",),
                    v_model=("active_time", None),
                    density="compact",
                    hide_details=True,
                    style="margin-bottom: 8px;",
                )
                v3.VSelect(
                    label="Field",
                    items=("available_fields",),
                    v_model=("active_field", "p"),
                    density="compact",
                    hide_details=True,
                    style="margin-bottom: 12px;",
                )
                # PyVista render widget — loaded lazily when drawer opens
                v3.VAlert(
                    text="3D viewer available when a case with VTK data is selected.",
                    type="info",
                    variant="tonal",
                    density="compact",
                    v_if="!active_time",
                )

            # ── Mode: convergence ──────────────────────────────────────────
            with v3.VContainer(
                v_if="drawer_mode === 'convergence'",
                fluid=True,
                style="padding: 12px; text-align: center;",
            ):
                v3.VAlert(
                    text="No residuals available for this case.",
                    type="warning",
                    variant="tonal",
                    density="compact",
                    v_if="!drawer_convergence_img",
                )
                # Show base64 image when available
                v3.Html(
                    tag="img",
                    v_if="drawer_convergence_img",
                    src=("drawer_convergence_img",),
                    style="max-width: 100%; border-radius: 4px;",
                )

            # ── Mode: files ────────────────────────────────────────────────
            with v3.VContainer(
                v_if="drawer_mode === 'files'",
                fluid=True,
                style="padding: 12px;",
            ):
                v3.VDataTable(
                    headers=("drawer_file_headers", [
                        {"title": "Path",   "key": "path"},
                        {"title": "Local",  "key": "local"},
                        {"title": "Remote", "key": "remote"},
                    ]),
                    items=("drawer_files", []),
                    density="compact",
                    hide_default_footer=True,
                )

            # ── Mode: stats ────────────────────────────────────────────────
            with v3.VContainer(
                v_if="drawer_mode === 'stats'",
                fluid=True,
                style="padding: 12px;",
            ):
                v3.VDataTable(
                    headers=("drawer_stats_headers", [
                        {"title": "Key",   "key": "key"},
                        {"title": "Value", "key": "value"},
                    ]),
                    items=("drawer_stats", []),
                    density="compact",
                    hide_default_footer=True,
                )

    # ── Controller helpers ────────────────────────────────────────────────

    def open_viewer(self, case_id: str) -> None:
        """Open the drawer in viewer mode for *case_id*."""
        self.engine.open_drawer_viewer(case_id)
        self.state.drawer_case_id = case_id
        self.state.drawer_mode = "viewer"
        self.state.available_times = self.engine.available_times
        self.state.drawer_open = True

    def open_convergence(self, case_id: str) -> None:
        """Open the drawer in convergence mode for *case_id*."""
        self.engine.open_drawer_convergence(case_id)
        self.state.drawer_case_id = case_id
        self.state.drawer_mode = "convergence"
        self.state.drawer_convergence_img = self._render_convergence(case_id)
        self.state.drawer_open = True

    def open_files(self, case_id: str, location: str = "local") -> None:
        """Open the drawer in file-list mode for *case_id*."""
        self.state.drawer_case_id = case_id
        self.state.drawer_mode = "files"
        self.state.drawer_files = self._load_files(case_id)
        self.state.drawer_open = True

    def open_stats(self, case_id: str) -> None:
        """Open the drawer in stats mode for *case_id*."""
        self.state.drawer_case_id = case_id
        self.state.drawer_mode = "stats"
        self.state.drawer_stats = self._load_stats(case_id)
        self.state.drawer_open = True

    # ── Private ───────────────────────────────────────────────────────────

    def _render_convergence(self, case_id: str) -> str:
        """Render residuals as a base64-encoded PNG using matplotlib."""
        row = self.engine.db.get_case(case_id)
        if not row:
            return ""
        residuals = (row.get("results") or {}).get("residuals")
        if not residuals:
            return ""

        try:
            import matplotlib
            matplotlib.use("Agg")
            import matplotlib.pyplot as plt  # noqa: PLC0415

            fig, ax = plt.subplots(figsize=(6, 3))
            if isinstance(residuals, dict):
                for field, values in residuals.items():
                    ax.semilogy(values, label=field)
                ax.legend(fontsize=8)
            elif isinstance(residuals, list):
                ax.semilogy(residuals)
            ax.set_xlabel("Iteration")
            ax.set_ylabel("Residual")
            ax.set_title(f"Convergence — {case_id}")
            fig.tight_layout()

            buf = io.BytesIO()
            fig.savefig(buf, format="png", dpi=100)
            plt.close(fig)
            buf.seek(0)
            encoded = base64.b64encode(buf.read()).decode("ascii")
            return f"data:image/png;base64,{encoded}"
        except Exception:
            return ""

    def _load_files(self, case_id: str) -> list[dict]:
        """Return file inventory rows for the drawer table."""
        try:
            inv = self.engine.get_inventory(case_id)
            return [
                {
                    "path":   f.rel_path,
                    "local":  "yes" if f.local else "—",
                    "remote": "yes" if f.remote else "—",
                }
                for f in inv.files
            ]
        except Exception:
            return []

    def _load_stats(self, case_id: str) -> list[dict]:
        """Return results as key/value rows for the drawer table."""
        row = self.engine.db.get_case(case_id)
        if not row:
            return []
        results = row.get("results") or {}
        return [{"key": k, "value": str(v)} for k, v in results.items()]
