"""
Cases view — dual-table layout with expandable inline panels.

Layout:
  Back button + project header
  Group filter chips + search
  Global action toolbar
  Two side-by-side tables:
    Left  → Local cases (files on disk)
    Right → Remote cases (files on HPC)
  Each row has action icons that expand a detail panel below the row.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from trame.widgets import vuetify3 as v3
from trame.widgets import html as tw_html

if TYPE_CHECKING:
    from app.engine import Engine
    from app.views.drawer import DrawerView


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

# CSS grid for table rows
_GRID_LOCAL = "display: grid; grid-template-columns: 2fr 1fr 1fr 130px; align-items: center; padding: 6px 12px;"
_GRID_REMOTE = "display: grid; grid-template-columns: 2fr 1fr 1fr 130px; align-items: center; padding: 6px 12px;"
_HEADER_EXTRA = "font-weight: 600; font-size: 0.8rem; opacity: 0.7; border-bottom: 1px solid rgba(255,255,255,0.12);"
_ROW_EXTRA = "border-bottom: 1px solid rgba(255,255,255,0.05);"


class CasesView:
    """Project-level cases view with dual local/remote tables."""

    def __init__(self, engine: "Engine", ctrl, state, drawer: "DrawerView" = None):
        self.engine = engine
        self.ctrl = ctrl
        self.state = state
        self.drawer = drawer

    def build(self) -> None:
        rows = self._get_rows()
        local_cases = [r for r in rows if r.get("local_dir")]
        remote_cases = [r for r in rows if r.get("remote_dir")]
        self.state.cases_data = rows
        self.state.selected_case_ids = []
        self.state.active_group_filter = None
        self.state.cases_search = ""

        # ── Back + project header ────────────────────────────────────────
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

        # ── Group filter chips ───────────────────────────────────────────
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

        # ── Global actions toolbar ───────────────────────────────────────
        with v3.VRow(no_gutters=True, style="margin-bottom: 12px; gap: 8px;"):
            v3.VBtn("Import", prepend_icon="mdi-file-import", variant="tonal", size="small", click=self._import_manifest)
            v3.VBtn("New sweep", prepend_icon="mdi-rocket-launch", variant="tonal", size="small", click=self._new_sweep)
            v3.VBtn("Export CSV", prepend_icon="mdi-file-delimited", variant="tonal", size="small", click=self._export_csv)
            v3.VBtn("Poll all", prepend_icon="mdi-sync", variant="tonal", size="small", click=self._poll_all, disabled=("offline",))
            v3.VBtn("Download all", prepend_icon="mdi-cloud-download", variant="tonal", size="small", click=self._download_all, disabled=("offline",))
            v3.VBtn("Compare convergence", prepend_icon="mdi-chart-multiple", variant="tonal", size="small", click=self._compare_convergence)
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

        # ── Dual tables (side by side) ───────────────────────────────────
        with tw_html.Div(style="display: flex; gap: 16px; align-items: flex-start;"):
            # ── LEFT: Local cases ────────────────────────────────────────
            with tw_html.Div(style="flex: 1; min-width: 0;"):
                with v3.VCard(elevation=1, rounded="lg"):
                    with v3.VCardTitle(style="font-size: 0.95rem; padding: 10px 16px;"):
                        v3.VIcon("mdi-laptop", size="small", classes="mr-2")
                        tw_html.Span(f"Local cases ({len(local_cases)})")
                    with v3.VCardText(style="padding: 0;"):
                        # Header
                        with tw_html.Div(style=_GRID_LOCAL + _HEADER_EXTRA):
                            tw_html.Span("Case ID")
                            tw_html.Span("Group")
                            tw_html.Span("State")
                            tw_html.Span("Actions")

                        # Rows
                        if not local_cases:
                            with v3.VAlert(
                                type="info", variant="tonal", density="compact",
                                style="margin: 12px;",
                            ):
                                tw_html.Span("No local cases")
                        for case in local_cases:
                            cid = case["case_id"]
                            self._build_local_row(case)

            # ── RIGHT: Remote cases ──────────────────────────────────────
            with tw_html.Div(style="flex: 1; min-width: 0;"):
                with v3.VCard(elevation=1, rounded="lg"):
                    with v3.VCardTitle(style="font-size: 0.95rem; padding: 10px 16px;"):
                        v3.VIcon("mdi-server", size="small", classes="mr-2")
                        tw_html.Span(f"Remote cases ({len(remote_cases)})")
                    with v3.VCardText(style="padding: 0;"):
                        # Header
                        with tw_html.Div(style=_GRID_REMOTE + _HEADER_EXTRA):
                            tw_html.Span("Case ID")
                            tw_html.Span("Group")
                            tw_html.Span("State")
                            tw_html.Span("Actions")

                        # Rows
                        if not remote_cases:
                            with v3.VAlert(
                                type="info", variant="tonal", density="compact",
                                style="margin: 12px;",
                            ):
                                tw_html.Span("No remote cases")
                        for case in remote_cases:
                            self._build_remote_row(case)

    # ── Row builders ────────────────────────────────────────────────────

    def _build_local_row(self, case: dict) -> None:
        """Build a single local table row + expandable panel."""
        cid = case["case_id"]
        state_color = STATE_COLORS.get(case.get("state", ""), "secondary")

        with tw_html.Div(style=_GRID_LOCAL + _ROW_EXTRA):
            tw_html.Span(cid, style="font-size: 0.85rem; font-weight: 500;")
            tw_html.Span(case.get("group_name", "—"), style="font-size: 0.82rem; opacity: 0.8;")
            v3.VChip(
                case.get("state", "—"),
                color=state_color,
                size="x-small",
                variant="tonal",
            )
            with tw_html.Div(style="display: flex; gap: 2px;"):
                v3.VBtn(
                    icon="mdi-folder-open",
                    variant="text",
                    size="x-small",
                    color="info",
                    click=lambda cid=cid: self._toggle_local_expand(cid, "files"),
                )
                v3.VBtn(
                    icon="mdi-tune",
                    variant="text",
                    size="x-small",
                    color="warning",
                    click=lambda cid=cid: self._toggle_local_expand(cid, "params"),
                )
                # Mesh icon — color depends on availability
                has_local_mesh = bool(case.get("local_dir") and Path(case["local_dir"]).exists())
                has_remote = bool(case.get("remote_dir"))
                mesh_color = "success" if has_local_mesh else ("info" if has_remote else "")
                v3.VBtn(
                    icon="mdi-cube-outline",
                    variant="text",
                    size="x-small",
                    color=mesh_color,
                    disabled=not has_local_mesh and not has_remote,
                    click=lambda cid=cid: self._toggle_local_expand(cid, "mesh"),
                )

        # ── Expandable panel ─────────────────────────────────────────
        with v3.VSheet(
            v_if=f"local_expanded_id === '{cid}'",
            color="surface-variant",
            style="padding: 12px 16px; margin: 0 8px 4px 8px; border-radius: 8px;",
        ):
            # Files panel
            with tw_html.Div(v_if="local_expanded_mode === 'files'"):
                v3.VDataTable(
                    headers=("panel_file_headers", [
                        {"title": "Path", "key": "path"},
                        {"title": "Local", "key": "local"},
                        {"title": "Remote", "key": "remote"},
                    ]),
                    items=("panel_files", []),
                    density="compact",
                    hide_default_footer=True,
                )

            # Params panel
            with tw_html.Div(v_if="local_expanded_mode === 'params'"):
                v3.VDataTable(
                    headers=("panel_param_headers", [
                        {"title": "Parameter", "key": "key"},
                        {"title": "Value", "key": "value"},
                    ]),
                    items=("panel_params", []),
                    density="compact",
                    hide_default_footer=True,
                )

            # Mesh panel
            with tw_html.Div(v_if="local_expanded_mode === 'mesh'"):
                # Show case directory info
                if has_local_mesh:
                    v3.VAlert(
                        type="success", variant="tonal", density="compact",
                        style="margin-bottom: 8px;",
                        text=f"Local directory: {case.get('local_dir', '—')}",
                    )
                    v3.VBtn(
                        "Open 3D viewer",
                        prepend_icon="mdi-cube-scan",
                        variant="tonal",
                        color="primary",
                        size="small",
                        click=lambda cid=cid: self._open_viewer(cid),
                    )
                elif has_remote:
                    v3.VAlert(
                        type="info", variant="tonal", density="compact",
                        style="margin-bottom: 8px;",
                        text="Mesh available on remote only — download first.",
                    )
                    v3.VBtn(
                        "Download mesh",
                        prepend_icon="mdi-cloud-download",
                        variant="tonal",
                        color="info",
                        size="small",
                        disabled=("offline",),
                        click=lambda cid=cid: self._download_mesh(cid),
                    )
                else:
                    v3.VAlert(
                        type="warning", variant="tonal", density="compact",
                        text="No mesh available for this case.",
                    )

    def _build_remote_row(self, case: dict) -> None:
        """Build a single remote table row + expandable panel."""
        cid = case["case_id"]
        state_color = STATE_COLORS.get(case.get("state", ""), "secondary")

        with tw_html.Div(style=_GRID_REMOTE + _ROW_EXTRA):
            tw_html.Span(cid, style="font-size: 0.85rem; font-weight: 500;")
            tw_html.Span(case.get("group_name", "—"), style="font-size: 0.82rem; opacity: 0.8;")
            v3.VChip(
                case.get("state", "—"),
                color=state_color,
                size="x-small",
                variant="tonal",
            )
            with tw_html.Div(style="display: flex; gap: 2px;"):
                v3.VBtn(
                    icon="mdi-chart-line",
                    variant="text",
                    size="x-small",
                    color="info",
                    disabled=not case.get("has_residuals"),
                    click=lambda cid=cid: self._toggle_remote_expand(cid, "convergence"),
                )
                v3.VBtn(
                    icon="mdi-clipboard-text",
                    variant="text",
                    size="x-small",
                    color="warning",
                    disabled=not case.get("has_results"),
                    click=lambda cid=cid: self._toggle_remote_expand(cid, "results"),
                )
                v3.VBtn(
                    icon="mdi-cloud-download",
                    variant="text",
                    size="x-small",
                    color="success",
                    disabled=("offline",),
                    click=lambda cid=cid: self._toggle_remote_expand(cid, "download"),
                )

        # ── Expandable panel ─────────────────────────────────────────
        with v3.VSheet(
            v_if=f"remote_expanded_id === '{cid}'",
            color="surface-variant",
            style="padding: 12px 16px; margin: 0 8px 4px 8px; border-radius: 8px;",
        ):
            # Convergence panel
            with tw_html.Div(v_if="remote_expanded_mode === 'convergence'"):
                v3.VAlert(
                    text="No residuals available.",
                    type="warning",
                    variant="tonal",
                    density="compact",
                    v_if="!panel_convergence_img",
                )
                tw_html.Img(
                    v_if="panel_convergence_img",
                    src=("panel_convergence_img",),
                    style="max-width: 100%; border-radius: 4px;",
                )

            # Results panel
            with tw_html.Div(v_if="remote_expanded_mode === 'results'"):
                v3.VDataTable(
                    headers=("panel_stats_headers", [
                        {"title": "Key", "key": "key"},
                        {"title": "Value", "key": "value"},
                    ]),
                    items=("panel_stats", []),
                    density="compact",
                    hide_default_footer=True,
                )

            # Download panel
            with tw_html.Div(v_if="remote_expanded_mode === 'download'"):
                with v3.VRow(no_gutters=True, style="gap: 8px;"):
                    v3.VBtn(
                        "Full results",
                        prepend_icon="mdi-download",
                        variant="tonal",
                        color="primary",
                        size="small",
                        disabled=("offline",),
                        click=lambda cid=cid: self._download_full(cid),
                    )
                    v3.VBtn(
                        "Logs only",
                        prepend_icon="mdi-file-document",
                        variant="tonal",
                        color="info",
                        size="small",
                        disabled=("offline",),
                        click=lambda cid=cid: self._download_logs(cid),
                    )
                    v3.VBtn(
                        "Mesh only",
                        prepend_icon="mdi-cube-outline",
                        variant="tonal",
                        color="secondary",
                        size="small",
                        disabled=("offline",),
                        click=lambda cid=cid: self._download_mesh(cid),
                    )
                    v3.VBtn(
                        "Open 3D viewer",
                        prepend_icon="mdi-cube-scan",
                        variant="tonal",
                        color="success",
                        size="small",
                        click=lambda cid=cid: self._open_viewer(cid),
                    )

    # ── Expand toggle callbacks ─────────────────────────────────────────

    def _toggle_local_expand(self, case_id: str, mode: str) -> None:
        """Toggle expand panel for local table."""
        if self.state.local_expanded_id == case_id and self.state.local_expanded_mode == mode:
            self.state.local_expanded_id = None
            self.state.local_expanded_mode = None
            return

        self.state.local_expanded_id = case_id
        self.state.local_expanded_mode = mode

        if mode == "files" and self.drawer:
            self.state.panel_files = self.drawer._load_files(case_id)
        elif mode == "params":
            row = self.engine.db.get_case(case_id)
            params = (row.get("parameters") or {}) if row else {}
            self.state.panel_params = [{"key": k, "value": str(v)} for k, v in params.items()]

    def _toggle_remote_expand(self, case_id: str, mode: str) -> None:
        """Toggle expand panel for remote table."""
        if self.state.remote_expanded_id == case_id and self.state.remote_expanded_mode == mode:
            self.state.remote_expanded_id = None
            self.state.remote_expanded_mode = None
            return

        self.state.remote_expanded_id = case_id
        self.state.remote_expanded_mode = mode

        if mode == "convergence" and self.drawer:
            self.state.panel_convergence_img = self.drawer._render_convergence(case_id)
        elif mode == "results" and self.drawer:
            self.state.panel_stats = self.drawer._load_stats(case_id)

    # ── Viewer / Download actions ────────────────────────────────────

    def _open_viewer(self, case_id: str) -> None:
        """Open the 3D viewer for a case."""
        self.ctrl.open_drawer_viewer(case_id)

    def _download_full(self, case_id: str) -> None:
        """Download all timesteps for a case."""
        try:
            self.state.status_msg = f"Downloading results for {case_id}..."
            self.state.loading = True
            times = self.engine.fetcher.list_remote_times(case_id)
            for t in times:
                self.engine.fetcher.fetch_timestep(case_id, t)
            self.state.status_msg = f"Downloaded {len(times)} timesteps for {case_id}"
        except Exception as exc:
            self.state.status_msg = f"Download failed: {exc}"
        finally:
            self.state.loading = False

    def _download_logs(self, case_id: str) -> None:
        """Download logs only for a case."""
        try:
            self.state.status_msg = f"Downloading logs for {case_id}..."
            self.engine.fetcher.fetch_logs(case_id)
            self.state.status_msg = f"Logs downloaded for {case_id}"
        except Exception as exc:
            self.state.status_msg = f"Download failed: {exc}"

    def _download_mesh(self, case_id: str) -> None:
        """Download mesh from remote for a case."""
        try:
            self.state.status_msg = f"Downloading mesh for {case_id}..."
            self.engine.fetcher.fetch_mesh_only(case_id)
            self.state.status_msg = f"Mesh downloaded for {case_id}"
        except Exception as exc:
            self.state.status_msg = f"Download failed: {exc}"

    # ── Bulk actions ────────────────────────────────────────────────────

    def _compare_convergence(self) -> None:
        """Open overlay dialog with all cases' convergence plotted together."""
        rows = self._get_rows()
        case_ids = [r["case_id"] for r in rows if r.get("has_residuals")]
        if not case_ids:
            self.state.status_msg = "No cases with residuals to compare"
            return
        if self.drawer:
            self.state.overlay_convergence_img = self.drawer.render_convergence_overlay(case_ids)
            self.state.overlay_open = True

    def _download_all(self) -> None:
        """Download all remote cases (logs + latest timestep)."""
        rows = self._get_rows()
        remote = [r for r in rows if r.get("remote_dir")]
        if not remote:
            self.state.status_msg = "No remote cases to download"
            return
        try:
            self.state.loading = True
            count = 0
            for case in remote:
                cid = case["case_id"]
                self.state.status_msg = f"Downloading {cid}..."
                try:
                    self.engine.fetcher.fetch_logs(cid)
                    times = self.engine.fetcher.list_remote_times(cid)
                    if times:
                        self.engine.fetcher.fetch_timestep(cid, times[-1])
                    count += 1
                except Exception:
                    pass
            self.state.status_msg = f"Downloaded {count}/{len(remote)} cases"
        except Exception as exc:
            self.state.status_msg = f"Batch download failed: {exc}"
        finally:
            self.state.loading = False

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
        except Exception as exc:
            self.state.status_msg = f"Poll failed: {exc}"

    def _poll_selected(self) -> None:
        ids = list(self.state.selected_case_ids or [])
        if not ids:
            return
        try:
            result = self.engine.poll_convergence(case_ids=ids)
            self.state.status_msg = f"Polled {len(result)} cases"
        except Exception as exc:
            self.state.status_msg = f"Poll failed: {exc}"

    def _submit_selected(self) -> None:
        ids = list(self.state.selected_case_ids or [])
        if not ids:
            return
        try:
            scheduler = self.engine.get_scheduler()
            count = 0
            for cid in ids:
                row = self.engine.db.get_case(cid)
                if row and row["state"] == "created":
                    remote_dir = row.get("remote_dir", "")
                    job_id = scheduler.submit(remote_dir)
                    from hpc_sim.core.state import CaseState
                    self.engine.db.update_state(cid, CaseState.SUBMITTED, job_id=job_id)
                    count += 1
            self.state.status_msg = f"Submitted {count} cases"
        except Exception as exc:
            self.state.status_msg = f"Submit failed: {exc}"

    def _cancel_selected(self) -> None:
        ids = list(self.state.selected_case_ids or [])
        if not ids:
            return
        try:
            scheduler = self.engine.get_scheduler()
            count = 0
            for cid in ids:
                row = self.engine.db.get_case(cid)
                if row and row.get("job_id"):
                    scheduler.cancel(row["job_id"])
                    count += 1
            self.state.status_msg = f"Cancelled {count} jobs"
        except Exception as exc:
            self.state.status_msg = f"Cancel failed: {exc}"

    def _download_selected(self) -> None:
        ids = list(self.state.selected_case_ids or [])
        if not ids:
            return
        try:
            count = 0
            for cid in ids:
                times = self.engine.fetcher.list_remote_times(cid)
                for t in times:
                    self.engine.fetcher.fetch_timestep(cid, t)
                count += 1
            self.state.status_msg = f"Downloaded {count} cases"
        except Exception as exc:
            self.state.status_msg = f"Download failed: {exc}"

    def _inspect_log(self) -> None:
        ids = list(self.state.selected_case_ids or [])
        if ids:
            self.ctrl.open_drawer_stats(ids[0])

    def _retry_selected(self) -> None:
        ids = list(self.state.selected_case_ids or [])
        if not ids:
            return
        try:
            from hpc_sim.core.state import CaseState
            count = 0
            for cid in ids:
                row = self.engine.db.get_case(cid)
                if row and row["state"] in ("failed", "walltime"):
                    self.engine.db.update_state(cid, CaseState.CREATED)
                    count += 1
            self.state.status_msg = f"Reset {count} cases to created"
        except Exception as exc:
            self.state.status_msg = f"Retry failed: {exc}"

    def _import_manifest(self) -> None:
        self.state.active_view = "home"

    def _new_sweep(self) -> None:
        self.state.active_view = "home"

    # ── Data helpers ────────────────────────────────────────────────────

    def _get_rows(self) -> list[dict]:
        rows = self.engine.get_all_cases()
        for row in rows:
            params = row.get("parameters") or {}
            pairs = [f"{k}={v}" for k, v in list(params.items())[:2]]
            if len(params) > 2:
                pairs.append("…")
            row["params_str"] = ", ".join(pairs) or "—"

            t = row.get("latest_time") or 0
            t_end = row.get("end_time") or 0
            row["progress_pct"] = f"{100 * t / t_end:.0f}%" if t_end else "—"

            row["has_local"] = bool(row.get("local_dir"))
            row["has_remote"] = bool(row.get("remote_dir"))
            row["has_results"] = bool(row.get("results"))
            row["has_residuals"] = bool(
                (row.get("results") or {}).get("residuals")
            )
        return rows
