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
from pathlib import Path
from typing import TYPE_CHECKING

from trame.widgets import vuetify3 as v3
from trame.widgets import html as tw_html

if TYPE_CHECKING:
    from app.engine import Engine


class DrawerView:
    """Right-side navigation drawer."""

    def __init__(self, engine: "Engine", ctrl, state):
        self.engine = engine
        self.ctrl = ctrl
        self.state = state

    def build(self) -> None:
        """Build the case detail panel content (rendered inside a VDialog in main.py)."""
        # Initialise drawer state
        self.state.drawer_open = False
        self.state.drawer_mode = None    # "viewer" | "convergence" | "files" | "stats"
        self.state.drawer_case_id = None
        self.state.drawer_convergence_img = ""  # base64 PNG

        # Content card — the VDialog wrapper is in main.py
        with v3.VCard(style="min-height: 80vh;"):
            # ── Header ────────────────────────────────────────────────────
            with v3.VCardTitle(
                style="display: flex; align-items: center; padding: 12px 16px;"
            ):
                tw_html.Span(
                    v_text="drawer_case_id || 'Detail'",
                    style="flex: 1; font-size: 1rem;",
                )
                v3.VBtn(
                    icon="mdi-close",
                    variant="text",
                    size="small",
                    click="drawer_open = false",
                )
            v3.VDivider()

            # ── Mode: viewer ───────────────────────────────────────────────
            with v3.VCardText(
                v_if="drawer_mode === 'viewer'",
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
                v3.VAlert(
                    text="3D viewer available when a case with VTK data is selected.",
                    type="info",
                    variant="tonal",
                    density="compact",
                    v_if="!active_time",
                )

            # ── Mode: convergence ──────────────────────────────────────────
            with v3.VCardText(
                v_if="drawer_mode === 'convergence'",
                style="text-align: center;",
            ):
                v3.VAlert(
                    text="No residuals available for this case.",
                    type="warning",
                    variant="tonal",
                    density="compact",
                    v_if="!drawer_convergence_img",
                )
                tw_html.Img(
                    v_if="drawer_convergence_img",
                    src=("drawer_convergence_img",),
                    style="max-width: 100%; border-radius: 4px;",
                )

            # ── Mode: files ────────────────────────────────────────────────
            with v3.VCardText(
                v_if="drawer_mode === 'files'",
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
            with v3.VCardText(
                v_if="drawer_mode === 'stats'",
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
        return self._plot_residuals({case_id: residuals}, title=f"Convergence — {case_id}")

    def render_convergence_overlay(self, case_ids: list[str]) -> str:
        """Render multi-case convergence overlay as base64 PNG."""
        all_residuals = {}
        for cid in case_ids:
            row = self.engine.db.get_case(cid)
            if not row:
                continue
            residuals = (row.get("results") or {}).get("residuals")
            if residuals:
                all_residuals[cid] = residuals
        if not all_residuals:
            return ""
        return self._plot_residuals(all_residuals, title=f"Convergence — {len(all_residuals)} cases")

    def _plot_residuals(self, cases_residuals: dict, title: str = "Convergence") -> str:
        """Render residuals dict as base64 PNG. Supports single or multi-case."""
        try:
            import matplotlib
            matplotlib.use("Agg")
            import matplotlib.pyplot as plt

            _COLORS = ["#42a5f5", "#ef5350", "#66bb6a", "#ffa726", "#ab47bc", "#26c6da",
                        "#ec407a", "#78909c", "#8d6e63", "#7cb342"]

            multi_case = len(cases_residuals) > 1

            with plt.style.context("dark_background"):
                fig, ax = plt.subplots(figsize=(7, 4) if multi_case else (6, 3))
                fig.patch.set_facecolor("#0f1117")
                ax.set_facecolor("#1a1d27")

                color_idx = 0
                for case_id, residuals in cases_residuals.items():
                    if isinstance(residuals, dict):
                        for field, values in residuals.items():
                            label = f"{case_id}/{field}" if multi_case else field
                            ax.semilogy(values, label=label,
                                        color=_COLORS[color_idx % len(_COLORS)],
                                        linewidth=1.5, alpha=0.8)
                            color_idx += 1
                    elif isinstance(residuals, list):
                        ax.semilogy(residuals, label=case_id,
                                    color=_COLORS[color_idx % len(_COLORS)],
                                    linewidth=1.5)
                        color_idx += 1

                ax.legend(fontsize=7, facecolor="#1a1d27", edgecolor="#333",
                          ncol=2 if color_idx > 6 else 1, loc="upper right")
                ax.set_xlabel("Iteration")
                ax.set_ylabel("Residual")
                ax.set_title(title, fontsize=11)
                ax.grid(True, alpha=0.2)
                fig.tight_layout()

                buf = io.BytesIO()
                fig.savefig(buf, format="png", dpi=120, facecolor=fig.get_facecolor())
                plt.close(fig)
                buf.seek(0)
                encoded = base64.b64encode(buf.read()).decode("ascii")
                return f"data:image/png;base64,{encoded}"
        except Exception:
            return ""

    def _load_files(self, case_id: str) -> list[dict]:
        """Return file inventory rows for the drawer table.

        Falls back to local-only listing if SSH is unavailable.
        """
        # Try full inventory (needs SSH for remote comparison)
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
            pass
        # Fallback: list local files only
        row = self.engine.db.get_case(case_id)
        if not row or not row.get("local_dir"):
            return []
        local_dir = Path(row["local_dir"])
        if not local_dir.exists():
            return []
        return [
            {"path": str(f.relative_to(local_dir)), "local": "yes", "remote": "—"}
            for f in sorted(local_dir.rglob("*")) if f.is_file()
        ][:200]

    def _load_log(self, case_id: str) -> str:
        """Load solver log text for a case (last 200 lines).

        Searches local_dir then cache dir for log files.
        """
        row = self.engine.db.get_case(case_id)
        if not row:
            return "Case not found."
        search_dirs = []
        if row.get("local_dir"):
            search_dirs.append(Path(row["local_dir"]))
        if self.engine.fetcher:
            search_dirs.append(self.engine.fetcher.local_path(case_id))
        for log_dir in search_dirs:
            if not log_dir.exists():
                continue
            # Search for common OpenFOAM log names
            for pattern in ["log.simpleFoam", "log.*Foam", "log.*"]:
                logs = sorted(log_dir.glob(pattern))
                if logs:
                    try:
                        text = logs[0].read_text(errors="replace")
                        lines = text.splitlines()
                        return "\n".join(lines[-200:])
                    except Exception:
                        continue
        return "No log file found. Download logs first."

    def _load_stats(self, case_id: str) -> list[dict]:
        """Return results as key/value rows for the drawer table.

        Skips 'residuals' (large blob) and formats values nicely.
        """
        row = self.engine.db.get_case(case_id)
        if not row:
            return []
        results = row.get("results") or {}
        # Add useful case-level fields
        stats = []
        for field in ("state", "solver", "end_time", "ncpus"):
            val = row.get(field)
            if val is not None:
                stats.append({"key": field, "value": str(val)})
        # Add results fields (skip residuals blob and duplicates)
        seen = {s["key"] for s in stats}
        for k, v in results.items():
            if k == "residuals":
                if isinstance(v, dict):
                    fields = list(v.keys())
                    n_iter = max(len(vals) for vals in v.values()) if v else 0
                    stats.append({"key": "residual_fields", "value": ", ".join(fields)})
                    seen.add("residual_fields")
                    if "n_iterations" not in seen:
                        stats.append({"key": "n_iterations", "value": str(n_iter)})
                        seen.add("n_iterations")
                continue
            if k not in seen:
                stats.append({"key": k, "value": str(v)})
                seen.add(k)
        return stats
