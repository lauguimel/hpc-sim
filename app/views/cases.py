"""
Cases view — unified table with expandable inline panels.

Layout:
  Back button + project header
  Group filter chips + search (client-side filtering via v_if)
  Global action toolbar
  Single unified table (all cases, one entity per row)
    Each row: checkbox, case_id, group, state, progress, location, actions
    Expandable panel with tabs: Overview | Convergence | Results | Files | Log
  Bottom action bar (contextual to selection)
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

# CSS grid for unified table rows
_GRID = (
    "display: grid;"
    " grid-template-columns: 2.5fr 1fr 100px 100px 60px 160px;"
    " align-items: center; padding: 6px 12px;"
)
_HEADER_EXTRA = (
    "font-weight: 600; font-size: 0.8rem; opacity: 0.7;"
    " border-bottom: 1px solid rgba(255,255,255,0.12);"
)
_ROW_EXTRA = "border-bottom: 1px solid rgba(255,255,255,0.05); cursor: pointer;"

# Actions available per state
_STATE_ACTIONS: dict[str, list[tuple[str, str, str]]] = {
    # state: [(icon, tooltip, action_key), ...]
    "created":    [("mdi-tune", "Parameters", "overview")],
    "generated":  [("mdi-tune", "Parameters", "overview"), ("mdi-upload", "Upload", "upload")],
    "uploaded":   [("mdi-send", "Submit", "submit"), ("mdi-tune", "Parameters", "overview")],
    "submitted":  [("mdi-sync", "Poll", "poll"), ("mdi-stop", "Cancel", "cancel")],
    "queued":     [("mdi-sync", "Poll", "poll"), ("mdi-stop", "Cancel", "cancel")],
    "running":    [("mdi-sync", "Poll", "poll"), ("mdi-chart-line", "Convergence", "convergence"), ("mdi-stop", "Cancel", "cancel")],
    "completed":  [("mdi-cloud-download", "Download", "download"), ("mdi-chart-line", "Convergence", "convergence"), ("mdi-clipboard-text", "Results", "results")],
    "downloaded": [("mdi-cube-scan", "3D Viewer", "viewer"), ("mdi-chart-line", "Convergence", "convergence"), ("mdi-clipboard-text", "Results", "results"), ("mdi-folder-open", "Files", "files")],
    "failed":     [("mdi-refresh", "Retry", "retry"), ("mdi-file-document", "Log", "log")],
    "walltime":   [("mdi-refresh", "Retry", "retry"), ("mdi-file-document", "Log", "log"), ("mdi-chart-line", "Convergence", "convergence")],
}


class CasesView:
    """Project-level cases view with unified table and expand panels."""

    def __init__(self, engine: "Engine", ctrl, state, drawer: "DrawerView" = None):
        self.engine = engine
        self.ctrl = ctrl
        self.state = state
        self.drawer = drawer

        # ── Server-side expand method (callable from JS via trame.trigger) ──
        @ctrl.set("expand_case")
        def expand_case(case_id, tab="overview"):
            """Expand a case panel from the server side.

            Called from JS: ``trame.trigger('expand_case', ['cid', 'tab'])``
            Sets state and loads panel data with proper Vue reactivity.
            """
            state.expanded_case_id = case_id
            state.expanded_tab = tab
            self._load_panel_data(case_id, tab)
            state.pending_expand = ""

        @ctrl.set("collapse_case")
        def collapse_case():
            """Collapse the expanded panel."""
            state.expanded_case_id = None
            state.pending_expand = ""

        # Watchers for expand panel data loading
        @state.change("pending_expand")
        def _on_expand(pending_expand, **kwargs):
            if not pending_expand:
                return
            parts = pending_expand.split(":", 1)
            if len(parts) == 2:
                cid, tab = parts
                state.expanded_case_id = cid
                state.expanded_tab = tab
                self._load_panel_data(cid, tab)
            state.pending_expand = ""

        @state.change("expanded_tab")
        def _on_tab_change(expanded_tab, **kwargs):
            cid = state.expanded_case_id
            if cid and expanded_tab:
                self._load_panel_data(cid, expanded_tab)

        # Watcher for case actions (download, submit, etc.)
        @state.change("pending_case_action")
        def _on_case_action(pending_case_action, **kwargs):
            if not pending_case_action:
                return
            parts = pending_case_action.split(":", 1)
            if len(parts) == 2:
                self._handle_action(parts[0], parts[1])
            state.pending_case_action = ""

        # Watcher for selection → update action bar
        @state.change("selected_case_ids")
        def _on_selection(selected_case_ids, **kwargs):
            ids = list(selected_case_ids or [])
            if ids:
                state.action_bar_actions = engine.get_contextual_actions(ids)
            else:
                state.action_bar_actions = []

    def build(self) -> None:
        rows = self._get_rows()
        groups = sorted({r.get("group_name") for r in rows if r.get("group_name")})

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
            v3.VBtn("Import", prepend_icon="mdi-file-import", variant="tonal", size="small",
                    click=self._import_manifest)
            v3.VBtn("New sweep", prepend_icon="mdi-rocket-launch", variant="tonal", size="small",
                    click=self._new_sweep)
            v3.VBtn("Export CSV", prepend_icon="mdi-file-delimited", variant="tonal", size="small",
                    click=self._export_csv)
            v3.VBtn("Poll all", prepend_icon="mdi-sync", variant="tonal", size="small",
                    click=self._poll_all, disabled=("offline",))
            v3.VBtn("Download all", prepend_icon="mdi-cloud-download", variant="tonal", size="small",
                    click=self._download_all, disabled=("offline",))
            v3.VBtn("Compare convergence", prepend_icon="mdi-chart-multiple", variant="tonal", size="small",
                    click=self._compare_convergence)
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

        # ── Unified table ────────────────────────────────────────────────
        with v3.VCard(elevation=1, rounded="lg"):
            with v3.VCardTitle(style="font-size: 0.95rem; padding: 10px 16px;"):
                v3.VIcon("mdi-table", size="small", classes="mr-2")
                tw_html.Span(f"Cases ({len(rows)})")

            with v3.VCardText(style="padding: 0;"):
                # Header row
                with tw_html.Div(style=_GRID + _HEADER_EXTRA):
                    tw_html.Span("Case ID")
                    tw_html.Span("Group")
                    tw_html.Span("State")
                    tw_html.Span("Progress")
                    tw_html.Span("Loc.")
                    tw_html.Span("Actions")

                if not rows:
                    with v3.VAlert(
                        type="info", variant="tonal", density="compact",
                        style="margin: 12px;",
                    ):
                        tw_html.Span("No cases in this project")
                else:
                    for case in rows:
                        self._build_case_row(case)

        # ── Bottom action bar (contextual) ───────────────────────────────
        with tw_html.Div(
            v_if="selected_case_ids && selected_case_ids.length > 0",
            classes="action-bar",
            style="background: rgb(var(--v-theme-surface));",
        ):
            with tw_html.Div(style="display: flex; align-items: center; gap: 8px; flex-wrap: wrap;"):
                v3.VChip(
                    v_text="selected_case_ids.length + ' selected'",
                    size="small",
                    variant="tonal",
                    color="primary",
                )
                v3.VBtn("Submit", prepend_icon="mdi-send", variant="tonal", size="small",
                        color="primary",
                        v_if="action_bar_actions.includes('submit')",
                        click=self._submit_selected)
                v3.VBtn("Poll", prepend_icon="mdi-sync", variant="tonal", size="small",
                        v_if="action_bar_actions.includes('poll')",
                        click=self._poll_selected)
                v3.VBtn("Cancel", prepend_icon="mdi-stop", variant="tonal", size="small",
                        color="error",
                        v_if="action_bar_actions.includes('cancel')",
                        click=self._cancel_selected)
                v3.VBtn("Download", prepend_icon="mdi-cloud-download", variant="tonal", size="small",
                        color="success",
                        v_if="action_bar_actions.includes('download')",
                        click=self._download_selected)
                v3.VBtn("Retry", prepend_icon="mdi-refresh", variant="tonal", size="small",
                        color="warning",
                        v_if="action_bar_actions.includes('retry')",
                        click=self._retry_selected)
                v3.VBtn("Export", prepend_icon="mdi-file-delimited", variant="tonal", size="small",
                        v_if="action_bar_actions.includes('export')",
                        click=self._export_csv)
                v3.VSpacer()
                v3.VBtn("Clear", variant="text", size="small",
                        click="selected_case_ids = []")

    # ── Row builder ──────────────────────────────────────────────────────

    def _build_case_row(self, case: dict) -> None:
        """Build a single table row + expandable panel below."""
        cid = case["case_id"]
        state_val = case.get("state", "")
        state_color = STATE_COLORS.get(state_val, "secondary")
        group = case.get("group_name", "—")
        has_local = bool(case.get("local_dir"))
        has_remote = bool(case.get("remote_dir"))
        progress_num = case.get("progress_pct_num", 0)

        # Client-side filter: hide rows not matching group/search
        filter_cond = (
            f"(!active_group_filter || active_group_filter === '{group}')"
            f" && (!cases_search || '{cid}'.toLowerCase().includes(cases_search.toLowerCase()))"
        )

        with tw_html.Div(v_if=filter_cond):
            # ── Data row ─────────────────────────────────────────────
            expand_click = (
                f"if (expanded_case_id === '{cid}') {{ expanded_case_id = null; }}"
                f" else {{ expanded_case_id = '{cid}'; expanded_tab = 'overview';"
                f" pending_expand = '{cid}:overview'; }}"
            )
            with tw_html.Div(style=_GRID + _ROW_EXTRA):
                # Case ID — clickable button to expand
                v3.VBtn(
                    cid,
                    variant="text",
                    size="small",
                    style="justify-content: flex-start; text-transform: none; font-weight: 500; font-size: 0.85rem; padding: 0; min-width: 0;",
                    click=expand_click,
                )
                # Group
                tw_html.Span(group, style="font-size: 0.82rem; opacity: 0.8;")
                # State chip
                v3.VChip(
                    state_val or "—",
                    color=state_color,
                    size="x-small",
                    variant="tonal",
                )
                # Progress
                if case.get("end_time") and case["end_time"] > 0:
                    v3.VProgressLinear(
                        model_value=progress_num,
                        color="success" if state_val in ("completed", "downloaded") else (
                            "info" if state_val == "running" else "warning"
                        ),
                        height=6,
                        rounded=True,
                        style="max-width: 80px;",
                    )
                else:
                    tw_html.Span("—", style="font-size: 0.8rem; opacity: 0.5;")
                # Location icons
                with tw_html.Div(style="display: flex; gap: 2px;"):
                    v3.VIcon(
                        "mdi-laptop",
                        size="x-small",
                        color="success" if has_local else "",
                        style="" if has_local else "opacity: 0.3;",
                    )
                    v3.VIcon(
                        "mdi-server",
                        size="x-small",
                        color="info" if has_remote else "",
                        style="" if has_remote else "opacity: 0.3;",
                    )
                # Action icons (contextual per state)
                with tw_html.Div(style="display: flex; gap: 2px;"):
                    actions = _STATE_ACTIONS.get(state_val, [])
                    for icon, tooltip, action_key in actions:
                        # Determine if this is a panel-open action or a server action
                        if action_key in ("overview", "convergence", "results", "files", "log"):
                            click_js = (
                                f"if (expanded_case_id === '{cid}' && expanded_tab === '{action_key}')"
                                f" {{ expanded_case_id = null; }}"
                                f" else {{ expanded_case_id = '{cid}'; expanded_tab = '{action_key}';"
                                f" pending_expand = '{cid}:{action_key}'; }}"
                            )
                        elif action_key == "viewer":
                            click_js = f"pending_case_action = 'open_viewer:{cid}'"
                        elif action_key == "download":
                            # Open expand with download panel
                            click_js = (
                                f"expanded_case_id = '{cid}'; expanded_tab = 'download';"
                                f" pending_expand = '{cid}:download';"
                            )
                        else:
                            click_js = f"pending_case_action = '{action_key}:{cid}'"
                        v3.VBtn(
                            icon=icon,
                            variant="text",
                            size="x-small",
                            click=click_js,
                        )

            # ── Expandable panel ─────────────────────────────────────
            with tw_html.Div(
                v_if=f"expanded_case_id === '{cid}'",
                style="padding: 12px 16px; margin: 0 8px 8px 8px; border-radius: 8px; background: rgb(var(--v-theme-surface-variant));",
            ):
                # Tab bar
                with v3.VTabs(
                    v_model=("expanded_tab", "overview"),
                    density="compact",
                    color="primary",
                ):
                    v3.VTab(value="overview", text="Overview", prepend_icon="mdi-information")
                    v3.VTab(value="convergence", text="Convergence", prepend_icon="mdi-chart-line")
                    v3.VTab(value="results", text="Results", prepend_icon="mdi-clipboard-text")
                    v3.VTab(value="files", text="Files", prepend_icon="mdi-folder-open")
                    v3.VTab(value="log", text="Log", prepend_icon="mdi-file-document")

                v3.VDivider(style="margin: 8px 0;")

                # ── Tab: Overview ──────────────────────────────────
                with tw_html.Div(v_if="expanded_tab === 'overview'"):
                    v3.VDataTable(
                        headers=("panel_kv_headers", [
                            {"title": "Key", "key": "key"},
                            {"title": "Value", "key": "value"},
                        ]),
                        items=("panel_overview", []),
                        density="compact",
                        hide_default_footer=True,
                    )

                # ── Tab: Convergence ───────────────────────────────
                with tw_html.Div(v_if="expanded_tab === 'convergence'", style="text-align: center;"):
                    v3.VAlert(
                        text="No residuals available for this case.",
                        type="warning", variant="tonal", density="compact",
                        v_if="!panel_convergence_img",
                    )
                    tw_html.Img(
                        v_if="panel_convergence_img",
                        src=("panel_convergence_img",),
                        style="max-width: 100%; border-radius: 4px;",
                    )

                # ── Tab: Results ───────────────────────────────────
                with tw_html.Div(v_if="expanded_tab === 'results'"):
                    v3.VDataTable(
                        headers=("panel_kv_headers", [
                            {"title": "Key", "key": "key"},
                            {"title": "Value", "key": "value"},
                        ]),
                        items=("panel_results", []),
                        density="compact",
                        hide_default_footer=True,
                    )

                # ── Tab: Files ─────────────────────────────────────
                with tw_html.Div(v_if="expanded_tab === 'files'"):
                    v3.VDataTable(
                        headers=("panel_files_headers", [
                            {"title": "Path", "key": "path"},
                            {"title": "Local", "key": "local"},
                            {"title": "Remote", "key": "remote"},
                        ]),
                        items=("panel_files", []),
                        density="compact",
                        hide_default_footer=True,
                    )

                # ── Tab: Log ───────────────────────────────────────
                with tw_html.Div(v_if="expanded_tab === 'log'"):
                    tw_html.Pre(
                        v_text="panel_log || 'Loading...'",
                        style=(
                            "font-size: 0.75rem; max-height: 400px; overflow: auto;"
                            " background: rgba(0,0,0,0.3); padding: 8px; border-radius: 4px;"
                            " white-space: pre-wrap; word-break: break-all;"
                        ),
                    )

                # ── Tab: Download (special, not in tab bar) ───────
                with tw_html.Div(v_if="expanded_tab === 'download'"):
                    with v3.VRow(no_gutters=True, style="gap: 8px;"):
                        v3.VBtn(
                            "Full results", prepend_icon="mdi-download",
                            variant="tonal", color="primary", size="small",
                            disabled=("offline",),
                            click=f"pending_case_action = 'download_full:{cid}'",
                        )
                        v3.VBtn(
                            "Logs only", prepend_icon="mdi-file-document",
                            variant="tonal", color="info", size="small",
                            disabled=("offline",),
                            click=f"pending_case_action = 'download_logs:{cid}'",
                        )
                        v3.VBtn(
                            "Mesh only", prepend_icon="mdi-cube-outline",
                            variant="tonal", color="secondary", size="small",
                            disabled=("offline",),
                            click=f"pending_case_action = 'download_mesh:{cid}'",
                        )
                        v3.VBtn(
                            "Open 3D viewer", prepend_icon="mdi-cube-scan",
                            variant="tonal", color="success", size="small",
                            click=f"pending_case_action = 'open_viewer:{cid}'",
                        )

    # ── Panel data loading ───────────────────────────────────────────────

    def _load_panel_data(self, case_id: str, tab: str) -> None:
        """Load data for the given tab of the expanded panel."""
        if tab == "overview":
            row = self.engine.db.get_case(case_id)
            if not row:
                self.state.panel_overview = []
                return
            items = []
            # Case metadata
            for k in ("case_id", "state", "group_name", "solver", "ncpus",
                       "end_time", "latest_time", "job_id", "local_dir", "remote_dir"):
                val = row.get(k)
                if val is not None:
                    items.append({"key": k, "value": str(val)})
            # Parameters
            params = row.get("parameters") or {}
            for k, v in params.items():
                items.append({"key": f"param.{k}", "value": str(v)})
            self.state.panel_overview = items

        elif tab == "convergence" and self.drawer:
            self.state.panel_convergence_img = self.drawer._render_convergence(case_id)

        elif tab == "results" and self.drawer:
            self.state.panel_results = self.drawer._load_stats(case_id)

        elif tab == "files" and self.drawer:
            self.state.panel_files = self.drawer._load_files(case_id)

        elif tab == "log" and self.drawer:
            self.state.panel_log = self.drawer._load_log(case_id)

    # ── Action handlers ──────────────────────────────────────────────────

    def _handle_action(self, action: str, case_id: str) -> None:
        """Handle a case action triggered from JS."""
        if action == "open_viewer":
            self._open_viewer(case_id)
        elif action == "download_full":
            self._download_full(case_id)
        elif action == "download_logs":
            self._download_logs(case_id)
        elif action == "download_mesh":
            self._download_mesh(case_id)
        elif action == "submit":
            self._submit_case(case_id)
        elif action == "cancel":
            self._cancel_case(case_id)
        elif action == "poll":
            self._poll_case(case_id)
        elif action == "retry":
            self._retry_case(case_id)

    def _open_viewer(self, case_id: str) -> None:
        self.ctrl.open_drawer_viewer(case_id)

    def _download_full(self, case_id: str) -> None:
        try:
            self.state.loading = True
            self.state.download_msg = f"Downloading {case_id}..."
            times = self.engine.fetcher.list_remote_times(case_id)
            total = len(times)
            for i, t in enumerate(times):
                self.state.download_progress = int(100 * (i + 1) / total) if total else 100
                self.state.download_msg = f"Downloading {case_id} ({i+1}/{total})..."
                self.engine.fetcher.fetch_timestep(case_id, t)
            self.state.status_msg = f"Downloaded {total} timesteps for {case_id}"
        except Exception as exc:
            self.state.status_msg = f"Download failed: {exc}"
        finally:
            self.state.loading = False
            self.state.download_progress = 0
            self.state.download_msg = ""

    def _download_logs(self, case_id: str) -> None:
        try:
            self.state.status_msg = f"Downloading logs for {case_id}..."
            self.engine.fetcher.fetch_logs(case_id)
            self.state.status_msg = f"Logs downloaded for {case_id}"
        except Exception as exc:
            self.state.status_msg = f"Download failed: {exc}"

    def _download_mesh(self, case_id: str) -> None:
        try:
            self.state.status_msg = f"Downloading mesh for {case_id}..."
            self.engine.fetcher.fetch_mesh_only(case_id)
            self.state.status_msg = f"Mesh downloaded for {case_id}"
        except Exception as exc:
            self.state.status_msg = f"Download failed: {exc}"

    def _submit_case(self, case_id: str) -> None:
        try:
            row = self.engine.db.get_case(case_id)
            if not row:
                return
            scheduler = self.engine.get_scheduler()
            remote_dir = row.get("remote_dir", "")
            job_id = scheduler.submit(remote_dir)
            from hpc_sim.core.state import CaseState
            self.engine.db.update_state(case_id, CaseState.SUBMITTED, job_id=job_id)
            self.state.status_msg = f"Submitted {case_id} (job {job_id})"
        except Exception as exc:
            self.state.status_msg = f"Submit failed: {exc}"

    def _cancel_case(self, case_id: str) -> None:
        try:
            row = self.engine.db.get_case(case_id)
            if row and row.get("job_id"):
                scheduler = self.engine.get_scheduler()
                scheduler.cancel(row["job_id"])
                self.state.status_msg = f"Cancelled {case_id}"
        except Exception as exc:
            self.state.status_msg = f"Cancel failed: {exc}"

    def _poll_case(self, case_id: str) -> None:
        try:
            result = self.engine.poll_convergence(case_ids=[case_id])
            action = result.get(case_id, "no change")
            self.state.status_msg = f"Polled {case_id}: {action}"
        except Exception as exc:
            self.state.status_msg = f"Poll failed: {exc}"

    def _retry_case(self, case_id: str) -> None:
        try:
            from hpc_sim.core.state import CaseState
            self.engine.db.update_state(case_id, CaseState.CREATED)
            self.state.status_msg = f"Reset {case_id} to created"
        except Exception as exc:
            self.state.status_msg = f"Retry failed: {exc}"

    # ── Bulk actions ─────────────────────────────────────────────────────

    def _compare_convergence(self) -> None:
        rows = self._get_rows()
        case_ids = [r["case_id"] for r in rows if r.get("has_residuals")]
        if not case_ids:
            self.state.status_msg = "No cases with residuals to compare"
            return
        if self.drawer:
            self.state.overlay_convergence_img = self.drawer.render_convergence_overlay(case_ids)
            self.state.overlay_open = True

    def _download_all(self) -> None:
        rows = self._get_rows()
        remote = [r for r in rows if r.get("remote_dir")]
        if not remote:
            self.state.status_msg = "No remote cases to download"
            return
        try:
            self.state.loading = True
            total = len(remote)
            count = 0
            for i, case in enumerate(remote):
                cid = case["case_id"]
                self.state.download_progress = int(100 * (i + 1) / total)
                self.state.download_msg = f"Downloading {cid} ({i+1}/{total})..."
                try:
                    self.engine.fetcher.fetch_logs(cid)
                    times = self.engine.fetcher.list_remote_times(cid)
                    if times:
                        self.engine.fetcher.fetch_timestep(cid, times[-1])
                    count += 1
                except Exception:
                    pass
            self.state.status_msg = f"Downloaded {count}/{total} cases"
        except Exception as exc:
            self.state.status_msg = f"Batch download failed: {exc}"
        finally:
            self.state.loading = False
            self.state.download_progress = 0
            self.state.download_msg = ""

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
            self.state.loading = True
            total = len(ids)
            count = 0
            for i, cid in enumerate(ids):
                self.state.download_progress = int(100 * (i + 1) / total)
                self.state.download_msg = f"Downloading {cid} ({i+1}/{total})..."
                times = self.engine.fetcher.list_remote_times(cid)
                for t in times:
                    self.engine.fetcher.fetch_timestep(cid, t)
                count += 1
            self.state.status_msg = f"Downloaded {count} cases"
        except Exception as exc:
            self.state.status_msg = f"Download failed: {exc}"
        finally:
            self.state.loading = False
            self.state.download_progress = 0
            self.state.download_msg = ""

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

    # ── Data helpers ─────────────────────────────────────────────────────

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
            row["progress_pct_num"] = round(100 * t / t_end) if t_end else 0

            row["has_local"] = bool(row.get("local_dir"))
            row["has_remote"] = bool(row.get("remote_dir"))
            row["has_results"] = bool(row.get("results"))
            row["has_residuals"] = bool(
                (row.get("results") or {}).get("residuals")
            )
        return rows
