"""
Home view — project cards with job counts.

Entry point of the hpc-sim dashboard.  Each project is shown as a card
with KPI chips (done / running / failed / pending) and an "Open" button
that navigates to the CasesView for that project.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from trame.widgets import vuetify3 as v3
from trame.widgets import html as tw_html

if TYPE_CHECKING:
    from app.engine import Engine

# Map DB state names to chip display properties
_STATE_CHIP = {
    "completed":  ("done",    "success"),
    "downloaded": ("done",    "success"),
    "running":    ("running", "info"),
    "failed":     ("failed",  "error"),
    "walltime":   ("failed",  "error"),
    "created":    ("pending", "warning"),
    "generated":  ("pending", "warning"),
    "uploaded":   ("pending", "warning"),
    "submitted":  ("pending", "warning"),
    "queued":     ("pending", "warning"),
}


class HomeView:
    """Dashboard home — project grid."""

    def __init__(self, engine: "Engine", ctrl, state):
        self.engine = engine
        self.ctrl = ctrl
        self.state = state

    def build(self) -> None:
        projects = self.engine.get_project_summary()

        # ── Title row ─────────────────────────────────────────────────────
        with v3.VRow(align="center", style="margin-bottom: 16px;"):
            with v3.VCol():
                v3.VCardTitle(
                    "hpc-sim",
                    style="font-size: 1.6rem; font-weight: 700; padding: 0;",
                )
            with v3.VCol(cols="auto"):
                v3.VBtn(
                    "+ Add project",
                    prepend_icon="mdi-plus",
                    color="primary",
                    variant="tonal",
                    size="small",
                    click="active_view = 'onboarding'",
                )

        if not projects:
            self._build_onboarding()
            return

        # ── Project cards ─────────────────────────────────────────────────
        with v3.VRow():
            for proj in projects:
                with v3.VCol(cols=12, sm=6, md=4):
                    self._build_project_card(proj)

    # ── Private ───────────────────────────────────────────────────────────

    def _build_project_card(self, proj: dict) -> None:
        """Render a single project card."""
        counts = proj.get("counts", {})
        total = counts.get("total", 0)

        # Aggregate counts into 4 buckets
        done = counts.get("completed", 0) + counts.get("downloaded", 0)
        running = counts.get("running", 0) + counts.get("queued", 0) + counts.get("submitted", 0)
        failed = counts.get("failed", 0) + counts.get("walltime", 0)
        pending = counts.get("created", 0) + counts.get("generated", 0) + counts.get("uploaded", 0)

        project_id = proj["project_id"]

        with v3.VCard(rounded="lg", elevation=2, style="margin-bottom: 8px;"):
            with v3.VCardTitle(style="font-size: 1rem; font-weight: 600;"):
                v3.VIcon("mdi-folder-open", size="small", classes="mr-2")
                tw_html.Span(v_text=f"'{proj['name']}'")
            with v3.VCardSubtitle(style="font-size: 0.8rem;"):
                profile = proj.get("profile_path") or "—"
                v3.VIcon("mdi-server", size="x-small", classes="mr-1")
                tw_html.Span(v_text=f"'{profile}'")

            with v3.VCardText():
                # KPI chips
                with v3.VRow(no_gutters=True, style="gap: 4px; flex-wrap: wrap;"):
                    if done:
                        v3.VChip(
                            f"{done} done",
                            color="success",
                            size="small",
                            variant="tonal",
                            prepend_icon="mdi-check-circle",
                        )
                    if running:
                        v3.VChip(
                            f"{running} running",
                            color="info",
                            size="small",
                            variant="tonal",
                            prepend_icon="mdi-play-circle",
                            __class="chip-running",
                        )
                    if failed:
                        v3.VChip(
                            f"{failed} failed",
                            color="error",
                            size="small",
                            variant="tonal",
                            prepend_icon="mdi-alert-circle",
                        )
                    if pending:
                        v3.VChip(
                            f"{pending} pending",
                            color="warning",
                            size="small",
                            variant="tonal",
                            prepend_icon="mdi-clock-outline",
                        )
                    if total == 0:
                        v3.VChip(
                            "no cases",
                            color="secondary",
                            size="small",
                            variant="outlined",
                            prepend_icon="mdi-package-variant",
                        )

            # Progress bar (only shown when project is in progress)
            if total > 0 and done < total:
                pct = round(100 * done / total) if total else 0
                # Determine color based on state
                bar_color = "info" if running else ("warning" if pending else "primary")
                v3.VProgressLinear(
                    model_value=pct,
                    color=bar_color,
                    height=6,
                    rounded=True,
                    style="margin: 0 16px;",
                )

            with v3.VCardActions():
                if total > 0:
                    v3.VChip(
                        f"{done}/{total}",
                        size="x-small",
                        variant="text",
                        classes="ml-2",
                    )
                v3.VSpacer()
                v3.VBtn(
                    "Open",
                    color="primary",
                    variant="tonal",
                    size="small",
                    prepend_icon="mdi-arrow-right",
                    click=f"active_project_id = '{project_id}'; active_view = 'project'",
                )

    def _build_onboarding(self) -> None:
        """Show onboarding panel when there are no projects."""
        with v3.VRow(justify="center", style="margin-top: 48px;"):
            with v3.VCol(cols=12, sm=8, md=5):
                with v3.VCard(rounded="lg", elevation=2, style="padding: 16px;"):
                    v3.VCardTitle("Import a project")
                    with v3.VCardText():
                        v3.VTextField(
                            v_model=("import_manifest_path", ""),
                            label="Path to manifest JSON",
                            prepend_inner_icon="mdi-file-import",
                            density="compact",
                            hide_details=True,
                            clearable=True,
                        )
                    with v3.VCardActions():
                        v3.VSpacer()
                        v3.VBtn(
                            "Import",
                            color="primary",
                            variant="tonal",
                            size="small",
                            prepend_icon="mdi-file-import",
                            disabled=("!import_manifest_path",),
                            click=self._do_import,
                        )

            with v3.VCol(cols=12, sm=8, md=5):
                with v3.VCard(rounded="lg", elevation=2, style="padding: 16px;"):
                    v3.VCardTitle("New sweep")
                    with v3.VCardText():
                        v3.VTextField(
                            v_model=("new_sweep_yaml_path", ""),
                            label="Path to sweep YAML",
                            prepend_inner_icon="mdi-file-cog",
                            density="compact",
                            hide_details=True,
                            clearable=True,
                        )
                    with v3.VCardActions():
                        v3.VSpacer()
                        v3.VBtn(
                            "Launch sweep",
                            color="secondary",
                            variant="tonal",
                            size="small",
                            prepend_icon="mdi-rocket-launch",
                            disabled=("!new_sweep_yaml_path",),
                            click=self._do_sweep,
                        )

    # ── Actions ────────────────────────────────────────────────────────────

    def _do_import(self) -> None:
        path = self.state.import_manifest_path
        if not path:
            return
        try:
            n = self.engine.import_project(path)
            self.state.status_msg = f"Imported {n} cases"
            self.state.import_manifest_path = ""
        except Exception as exc:
            self.state.status_msg = f"Import failed: {exc}"

    def _do_sweep(self) -> None:
        path = self.state.new_sweep_yaml_path
        if not path:
            return
        try:
            n = self.engine.launch_sweep(path)
            self.state.status_msg = f"Generated {n} cases"
            self.state.new_sweep_yaml_path = ""
        except Exception as exc:
            self.state.status_msg = f"Sweep failed: {exc}"
