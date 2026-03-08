"""
Home view — project cards with job counts.

Entry point of the hpc-sim dashboard.  Each project is shown as a card
with KPI chips (done / running / failed / pending) and an "Open" button
that navigates to the CasesView for that project.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from trame.widgets import vuetify3 as v3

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

        with v3.VCard(style="margin-bottom: 8px;"):
            with v3.VCardTitle(style="font-size: 1rem; font-weight: 600;"):
                v3.Html(tag="span", v_text=f"'{proj['name']}'")
            with v3.VCardSubtitle(style="font-size: 0.8rem;"):
                profile = proj.get("profile_path") or "—"
                v3.Html(tag="span", v_text=f"'{profile}'")

            with v3.VCardText():
                # KPI chips
                with v3.VRow(no_gutters=True, style="gap: 4px; flex-wrap: wrap;"):
                    if done:
                        v3.VChip(
                            f"{done} done",
                            color="success",
                            size="small",
                            variant="tonal",
                        )
                    if running:
                        v3.VChip(
                            f"{running} running",
                            color="info",
                            size="small",
                            variant="tonal",
                            __class="chip-running",
                        )
                    if failed:
                        v3.VChip(
                            f"{failed} failed",
                            color="error",
                            size="small",
                            variant="tonal",
                        )
                    if pending:
                        v3.VChip(
                            f"{pending} pending",
                            color="warning",
                            size="small",
                            variant="tonal",
                        )
                    if total == 0:
                        v3.VChip(
                            "no cases",
                            color="secondary",
                            size="small",
                            variant="outlined",
                        )

            with v3.VCardActions():
                v3.VSpacer()
                v3.VBtn(
                    "Open",
                    color="primary",
                    variant="tonal",
                    size="small",
                    click=f"active_project_id = '{project_id}'; active_view = 'project'",
                )

    def _build_onboarding(self) -> None:
        """Show onboarding panel when there are no projects."""
        with v3.VRow(justify="center", style="margin-top: 48px;"):
            with v3.VCol(cols=12, sm=8, md=5):
                with v3.VCard(style="padding: 16px;"):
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
                            disabled=("!import_manifest_path",),
                        )

            with v3.VCol(cols=12, sm=8, md=5):
                with v3.VCard(style="padding: 16px;"):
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
                            disabled=("!new_sweep_yaml_path",),
                        )
