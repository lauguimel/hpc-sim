"""
Files view — local vs remote inventory for the active case.

Shows what timesteps and static files exist locally vs on the HPC,
and lets you fetch what's missing.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from trame.widgets import vuetify3 as v3

if TYPE_CHECKING:
    from app.engine import Engine


class FilesView:
    def __init__(self, engine: Engine, ctrl, state):
        self.engine = engine
        self.ctrl = ctrl
        self.state = state

    def build(self):
        self.state.inv_timesteps = []
        self.state.inv_files = []
        self.state.selected_times = []
        self.state.selected_fields = []

        with v3.VRow():
            with v3.VCol(cols="auto"):
                v3.VBtn(
                    "Refresh Inventory",
                    prepend_icon="mdi-sync",
                    click=self._refresh,
                    variant="tonal",
                    size="small",
                )
            with v3.VCol(cols="auto"):
                v3.VBtn(
                    "Fetch Selected",
                    prepend_icon="mdi-cloud-download",
                    click=self._fetch_selected,
                    disabled=("selected_times.length === 0",),
                    color="primary",
                    variant="tonal",
                    size="small",
                )
            with v3.VCol(cols="auto"):
                v3.VBtn(
                    "Fetch All Remote",
                    prepend_icon="mdi-download-multiple",
                    click=self._fetch_all,
                    variant="tonal",
                    size="small",
                    color="secondary",
                )

        # Static files (mesh, system)
        v3.VCardTitle("Static files (mesh + system)")
        v3.VDataTable(
            headers=("file_headers", [
                {"title": "Path", "key": "rel_path"},
                {"title": "Local", "key": "local"},
                {"title": "Remote", "key": "remote"},
                {"title": "Status", "key": "status_icon"},
            ]),
            items=("inv_files",),
            density="compact",
            hide_default_footer=True,
        )

        v3.VSpacer(style="height: 16px;")

        # Timesteps
        v3.VCardTitle("Timesteps")
        v3.VDataTable(
            headers=("time_headers", [
                {"title": "Time", "key": "time"},
                {"title": "Local", "key": "local"},
                {"title": "Remote", "key": "remote"},
                {"title": "Missing fields (local)", "key": "missing"},
            ]),
            items=("inv_timesteps",),
            v_model_selected=("selected_times", []),
            show_select=True,
            item_value="time",
            density="compact",
            items_per_page=50,
        )

    # ── Actions ──────────────────────────────────────────────────────────

    def _refresh(self):
        case_id = self.state.active_case_id
        if not case_id:
            return
        inv = self.engine.get_inventory(case_id)
        self.state.inv_files = [
            {
                "rel_path": f.rel_path,
                "local": "✅" if f.local else "—",
                "remote": "✅" if f.remote else "—",
                "status_icon": f.status_icon,
            }
            for f in inv.files
        ]
        self.state.inv_timesteps = [
            {
                "time": t.time,
                "local": "✅" if t.local else "—",
                "remote": "✅" if t.remote else "—",
                "missing": ", ".join(t.fields_missing_locally) or "—",
            }
            for t in inv.timesteps
        ]
        n = len(inv.remote_only_timesteps)
        self.state.status_msg = inv.summary()

    def _fetch_selected(self):
        case_id = self.state.active_case_id
        if not case_id:
            return
        for time in self.state.selected_times:
            result = self.engine.fetcher.fetch_timestep(case_id, float(time))
            icon = "✅" if result.ok else "❌"
            self.state.status_msg = f"{icon} t={time} fetched"
        self._refresh()

    def _fetch_all(self):
        case_id = self.state.active_case_id
        if not case_id:
            return
        times = self.engine.fetcher.list_remote_times(case_id)
        for t in times:
            self.engine.fetcher.fetch_timestep(case_id, t)
        self.state.status_msg = f"Fetched {len(times)} timesteps"
        self._refresh()
