"""
Cases view — table of all simulation cases with actions.

Replaces the NiceGUI AG Grid from hpc-foam with a Trame/Vuetify DataTable.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from trame.widgets import vuetify3 as v3

if TYPE_CHECKING:
    from app.engine import Engine


STATE_COLORS = {
    "COMPLETED": "success",
    "RUNNING": "info",
    "QUEUED": "warning",
    "FAILED": "error",
    "DOWNLOADED": "success",
    "UPLOADED": "secondary",
    "CREATED": "secondary",
}

HEADERS = [
    {"title": "Case ID", "key": "case_id", "sortable": True},
    {"title": "Group", "key": "group_name", "sortable": True},
    {"title": "State", "key": "state", "sortable": True},
    {"title": "Progress", "key": "progress_pct", "sortable": True},
    {"title": "t / t_end", "key": "time_str", "sortable": False},
    {"title": "Converged", "key": "converged", "sortable": True},
    {"title": "Residual", "key": "max_residual", "sortable": True},
    {"title": "Solver", "key": "solver", "sortable": True},
    {"title": "CPUs", "key": "ncpus", "sortable": True},
    {"title": "Updated", "key": "updated_at", "sortable": True},
]


class CasesView:
    def __init__(self, engine: Engine, ctrl, state):
        self.engine = engine
        self.ctrl = ctrl
        self.state = state

    def build(self):
        # Load cases into state
        rows = self._get_rows()
        self.state.cases_rows = rows
        self.state.cases_selected = []
        self.state.cases_search = ""
        self.state.sweep_yaml_path = ""

        with v3.VRow():
            # Search
            with v3.VCol(cols=4):
                v3.VTextField(
                    v_model=("cases_search", ""),
                    label="Search",
                    prepend_inner_icon="mdi-magnify",
                    density="compact",
                    hide_details=True,
                    clearable=True,
                )
            v3.VSpacer()
            # Batch actions
            with v3.VCol(cols="auto"):
                v3.VBtn(
                    "View",
                    prepend_icon="mdi-eye",
                    click=self._view_selected,
                    disabled=("cases_selected.length !== 1",),
                    color="primary",
                    variant="tonal",
                    size="small",
                )
                v3.VBtn(
                    "Fetch Logs",
                    prepend_icon="mdi-download",
                    click=self._fetch_logs_selected,
                    disabled=("cases_selected.length === 0",),
                    variant="tonal",
                    size="small",
                    style="margin-left: 8px;",
                )
                v3.VBtn(
                    "Refresh",
                    prepend_icon="mdi-refresh",
                    click=self._refresh,
                    variant="tonal",
                    size="small",
                    style="margin-left: 8px;",
                )
                v3.VBtn(
                    "Export CSV",
                    prepend_icon="mdi-file-delimited",
                    click=self._export_csv,
                    variant="tonal",
                    size="small",
                    style="margin-left: 8px;",
                )

        # Sweep launch toolbar
        with v3.VRow(style="margin-top: 4px;"):
            with v3.VCol(cols=6):
                v3.VTextField(
                    v_model=("sweep_yaml_path", ""),
                    label="Sweep YAML path",
                    prepend_inner_icon="mdi-file-cog",
                    density="compact",
                    hide_details=True,
                    clearable=True,
                )
            with v3.VCol(cols="auto"):
                v3.VBtn(
                    "Launch Sweep",
                    prepend_icon="mdi-rocket-launch",
                    click=self._launch_sweep,
                    disabled=("!sweep_yaml_path",),
                    color="secondary",
                    variant="tonal",
                    size="small",
                )

        # Data table
        v3.VDataTable(
            headers=("headers", HEADERS),
            items=("cases_rows",),
            v_model_selected=("cases_selected", []),
            search=("cases_search",),
            show_select=True,
            item_value="case_id",
            density="compact",
            hover=True,
            items_per_page=25,
            __properties=["item-value"],
        )

    # ── Actions ──────────────────────────────────────────────────────────

    def _view_selected(self):
        if not self.state.cases_selected:
            return
        case_id = self.state.cases_selected[0]
        self.ctrl.select_case(case_id)
        self.state.active_tab = "viewer"

    def _fetch_logs_selected(self):
        for case_id in self.state.cases_selected:
            result = self.engine.fetcher.fetch_logs(case_id)
            icon = "✅" if result.ok else "❌"
            self.state.status_msg = f"{icon} {case_id}: logs fetched"

    def _refresh(self):
        self.state.cases_rows = self._get_rows()

    def _launch_sweep(self):
        yaml_path = self.state.sweep_yaml_path
        if not yaml_path:
            self.state.status_msg = "❌ No YAML path provided"
            return
        try:
            count = self.engine.launch_sweep(yaml_path)
            self.state.status_msg = f"✅ Launched sweep: {count} cases created"
            self.state.cases_rows = self._get_rows()
        except Exception as exc:
            self.state.status_msg = f"❌ Sweep failed: {exc}"

    def _export_csv(self):
        try:
            path = self.engine.export_results("results.csv")
            self.state.status_msg = f"✅ Exported to {path}"
        except Exception as exc:
            self.state.status_msg = f"❌ Export failed: {exc}"

    def _get_rows(self) -> list[dict]:
        rows = self.engine.get_all_cases()
        for row in rows:
            # Format progress
            t = row.get("latest_time") or 0
            t_end = row.get("end_time") or 0
            row["time_str"] = f"{t:.3g} / {t_end:.3g}" if t_end else str(t)
            row["progress_pct"] = (
                f"{100 * t / t_end:.0f}%" if t_end else "—"
            )
            row["converged"] = (
                "yes" if row.get("results", {}).get("converged")
                else "no" if row.get("results") else "—"
            )
            max_res = row.get("results", {}).get("max_final_residual")
            row["max_residual"] = f"{max_res:.2e}" if max_res else "—"
        return rows
