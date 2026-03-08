"""
Cases view — group chips, compact table, inline icons, action bar.

This is the project-level view that lists all simulation cases.
Navigation:
  Back button → home view
  Inline icons → open right drawer (viewer / convergence / files / stats)
  Action bar (fixed bottom) → context-sensitive bulk actions
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from trame.widgets import vuetify3 as v3

if TYPE_CHECKING:
    from app.engine import Engine


STATE_COLORS: dict[str, str] = {
    "completed":  "success",
    "downloaded": "success",
    "running":    "info",
    "queued":     "warning",
    "submitted":  "warning",
    "failed":     "error",
    "walltime":   "error",
    "created":    "secondary",
    "generated":  "secondary",
    "uploaded":   "secondary",
}

HEADERS = [
    {"title": "Case ID",  "key": "case_id",    "sortable": True},
    {"title": "Group",    "key": "group_name", "sortable": True},
    {"title": "Params",   "key": "params_str", "sortable": False},
    {"title": "State",    "key": "state",      "sortable": True},
    {"title": "Progress", "key": "progress_pct", "sortable": True},
    {"title": "Actions",  "key": "actions",    "sortable": False},
]


class CasesView:
    """Project-level cases view."""

    def __init__(self, engine: "Engine", ctrl, state):
        self.engine = engine
        self.ctrl = ctrl
        self.state = state

    def build(self) -> None:
        # Initialise state variables
        rows = self._get_rows()
        self.state.cases_data = rows
        self.state.selected_case_ids = []
        self.state.active_group_filter = None
        self.state.cases_search = ""

        # ── Back + project header ──────────────────────────────────────────
        with v3.VRow(align="center", style="margin-bottom: 8px;"):
            with v3.VCol(cols="auto"):
                v3.VBtn(
                    prepend_icon="mdi-arrow-left",
                    text="Back",
                    variant="text",
                    click="active_view = 'home'",
                )
            with v3.VCol():
                v3.VCardTitle(
                    v_text="active_project_id || 'All cases'",
                    style="padding: 0; font-size: 1.2rem;",
                )

        # ── Group filter chips ─────────────────────────────────────────────
        groups = sorted({r.get("group_name") for r in rows if r.get("group_name")})
        if groups:
            with v3.VRow(no_gutters=True, style="margin-bottom: 8px; gap: 6px; flex-wrap: wrap;"):
                v3.VChip(
                    "All",
                    color=("active_group_filter === null ? 'primary' : ''",),
                    variant="tonal",
                    size="small",
                    click="active_group_filter = null",
                )
                for g in groups:
                    v3.VChip(
                        g,
                        color=(f"active_group_filter === '{g}' ? 'primary' : ''",),
                        variant="tonal",
                        size="small",
                        click=f"active_group_filter = '{g}'",
                    )

        # ── Global actions toolbar ─────────────────────────────────────────
        with v3.VRow(no_gutters=True, style="margin-bottom: 12px; gap: 8px;"):
            v3.VBtn(
                "Import",
                prepend_icon="mdi-file-import",
                variant="tonal",
                size="small",
            )
            v3.VBtn(
                "New sweep",
                prepend_icon="mdi-rocket-launch",
                variant="tonal",
                size="small",
            )
            v3.VBtn(
                "Export CSV",
                prepend_icon="mdi-file-delimited",
                variant="tonal",
                size="small",
                click=self._export_csv,
            )
            v3.VBtn(
                "Poll all",
                prepend_icon="mdi-sync",
                variant="tonal",
                size="small",
                click=self._poll_all,
            )
            v3.VSpacer()
            v3.VTextField(
                v_model=("cases_search", ""),
                label="Search",
                prepend_inner_icon="mdi-magnify",
                density="compact",
                hide_details=True,
                clearable=True,
                style="max-width: 240px;",
            )

        # ── Data table ────────────────────────────────────────────────────
        v3.VDataTable(
            headers=("cases_headers", HEADERS),
            items=("cases_data",),
            v_model_selected=("selected_case_ids", []),
            search=("cases_search",),
            show_select=True,
            item_value="case_id",
            density="compact",
            hover=True,
            items_per_page=25,
            __properties=["item-value"],
        )

        # ── Fixed action bar (visible when cases selected) ─────────────────
        with v3.VSheet(
            v_if="selected_case_ids.length > 0",
            __class="action-bar",
            elevation=4,
        ):
            with v3.VRow(align="center", no_gutters=True):
                with v3.VCol(cols="auto", style="margin-right: 12px;"):
                    v3.VChip(
                        v_text="`${selected_case_ids.length} selected`",
                        size="small",
                        color="primary",
                        variant="tonal",
                    )
                with v3.VCol(no_gutters=True, style="display: flex; gap: 8px; flex-wrap: wrap;"):
                    # Context buttons — always rendered; disabled state handled server-side
                    # Submit (for created cases)
                    v3.VBtn(
                        "Submit",
                        prepend_icon="mdi-send",
                        size="small",
                        variant="tonal",
                        color="primary",
                    )
                    # Poll convergence (for running cases)
                    v3.VBtn(
                        "Poll convergence",
                        prepend_icon="mdi-chart-timeline",
                        size="small",
                        variant="tonal",
                        color="info",
                        click=self._poll_selected,
                    )
                    # Cancel (for running cases)
                    v3.VBtn(
                        "Cancel",
                        prepend_icon="mdi-stop",
                        size="small",
                        variant="tonal",
                        color="error",
                    )
                    # Download (for done cases)
                    v3.VBtn(
                        "Download",
                        prepend_icon="mdi-cloud-download",
                        size="small",
                        variant="tonal",
                        color="success",
                    )
                    # Inspect log (for failed cases)
                    v3.VBtn(
                        "Inspect log",
                        prepend_icon="mdi-file-search",
                        size="small",
                        variant="tonal",
                        color="warning",
                    )
                    # Retry (for failed cases)
                    v3.VBtn(
                        "Retry",
                        prepend_icon="mdi-restart",
                        size="small",
                        variant="tonal",
                        color="warning",
                    )
                with v3.VCol(cols="auto", style="margin-left: auto;"):
                    v3.VBtn(
                        "Deselect all",
                        prepend_icon="mdi-close",
                        size="small",
                        variant="text",
                        click="selected_case_ids = []",
                    )

    # ── Actions ──────────────────────────────────────────────────────────

    def _export_csv(self) -> None:
        try:
            path = self.engine.export_results("results.csv")
            self.state.status_msg = f"Exported to {path}"
        except Exception as exc:
            self.state.status_msg = f"Export failed: {exc}"

    def _poll_all(self) -> None:
        try:
            result = self.engine.poll_convergence()
            self.state.status_msg = f"Polled {len(result)} cases"
            self.state.cases_data = self._get_rows()
        except Exception as exc:
            self.state.status_msg = f"Poll failed: {exc}"

    def _poll_selected(self) -> None:
        ids = list(self.state.selected_case_ids or [])
        if not ids:
            return
        try:
            result = self.engine.poll_convergence(case_ids=ids)
            self.state.status_msg = f"Polled {len(result)} cases"
            self.state.cases_data = self._get_rows()
        except Exception as exc:
            self.state.status_msg = f"Poll failed: {exc}"

    # ── Data helpers ─────────────────────────────────────────────────────

    def _get_rows(self) -> list[dict]:
        rows = self.engine.get_all_cases()
        for row in rows:
            # Short params summary (first 2 key=value pairs)
            params = row.get("parameters") or {}
            pairs = [f"{k}={v}" for k, v in list(params.items())[:2]]
            if len(params) > 2:
                pairs.append("…")
            row["params_str"] = ", ".join(pairs) or "—"

            # Progress
            t = row.get("latest_time") or 0
            t_end = row.get("end_time") or 0
            row["progress_pct"] = (
                f"{100 * t / t_end:.0f}%" if t_end else "—"
            )

            # Inline icon flags (used by slot rendering)
            row["has_local"]     = bool(row.get("local_dir"))
            row["has_remote"]    = bool(row.get("remote_dir"))
            row["has_results"]   = bool(row.get("results"))
            row["has_residuals"] = bool(
                (row.get("results") or {}).get("residuals")
            )
        return rows
