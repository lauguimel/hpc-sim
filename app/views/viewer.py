"""
3D Viewer view — PyVista + Trame VTK widget.

Features:
- Timestep slider → lazy download → render
- Field selector (U, p, tau, ...)
- Color map picker
- Basic slice plane
- Camera reset
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pyvista as pv
from trame.widgets import vuetify3 as v3
from trame.widgets import vtk as vtkw

if TYPE_CHECKING:
    from app.engine import Engine


COLORMAPS = ["coolwarm", "viridis", "plasma", "RdBu", "turbo", "jet"]


class ViewerView:
    def __init__(self, engine: Engine, ctrl, state):
        self.engine = engine
        self.ctrl = ctrl
        self.state = state
        self.plotter = pv.Plotter(off_screen=True)
        self.plotter.background_color = "#0f1117"

    def build(self):
        with v3.VRow(style="height: 100%;"):
            # ── Left controls ─────────────────────────────────────────────
            with v3.VCol(cols=3, style="overflow-y: auto; padding: 8px;"):
                # Time selector
                v3.VSelect(
                    label="Timestep",
                    items=("available_times",),
                    v_model=("active_time", None),
                    density="compact",
                    hide_details=True,
                    change=(self._on_time_change, "[$event]"),
                )
                v3.VSpacer(style="height: 12px;")

                # Field selector
                v3.VSelect(
                    label="Field",
                    items=("available_fields",),
                    v_model=("active_field", "p"),
                    density="compact",
                    hide_details=True,
                    change=(self._on_field_change, "[$event]"),
                )
                v3.VSpacer(style="height: 12px;")

                # Colormap
                v3.VSelect(
                    label="Colormap",
                    items=("colormaps", COLORMAPS),
                    v_model=("colormap", "coolwarm"),
                    density="compact",
                    hide_details=True,
                    change=(self._on_colormap_change, "[$event]"),
                )
                v3.VSpacer(style="height: 12px;")

                # Scalar range
                with v3.VRow(no_gutters=True):
                    v3.VTextField(
                        label="Min",
                        v_model=("scalar_min", ""),
                        density="compact",
                        hide_details=True,
                        style="margin-right: 4px;",
                    )
                    v3.VTextField(
                        label="Max",
                        v_model=("scalar_max", ""),
                        density="compact",
                        hide_details=True,
                    )
                v3.VSpacer(style="height: 12px;")

                # View controls
                v3.VBtn(
                    "Reset Camera",
                    prepend_icon="mdi-camera-flip",
                    click=self._reset_camera,
                    block=True,
                    variant="tonal",
                    size="small",
                )
                v3.VSpacer(style="height: 8px;")
                v3.VBtn(
                    "Screenshot",
                    prepend_icon="mdi-camera",
                    click=self._screenshot,
                    block=True,
                    variant="tonal",
                    size="small",
                )
                v3.VSpacer(style="height: 16px;")

                # Stats
                with v3.VCard(variant="outlined"):
                    with v3.VCardText():
                        v3.VListItem(
                            title="Min value",
                            subtitle=("scalar_min || '—'",),
                            density="compact",
                        )
                        v3.VListItem(
                            title="Max value",
                            subtitle=("scalar_max || '—'",),
                            density="compact",
                        )

            # ── 3D Viewer ─────────────────────────────────────────────────
            with v3.VCol(cols=9, style="padding: 0; height: 100%;"):
                with v3.VCard(
                    style="height: 100%;",
                    flat=True,
                    color="background",
                ):
                    # PyVista render window embedded in Trame
                    vtkw.VtkRemoteView(
                        self.plotter.render_window,
                        ref="view",
                        style="height: 100%; width: 100%;",
                    )

    # ── Event handlers ───────────────────────────────────────────────────

    def _on_time_change(self, time):
        if time is None:
            return
        self.state.loading = True
        ok = self.engine.load_timestep(float(time), field=self.state.active_field)
        if ok and self.engine.mesh:
            self._update_render()
        self.state.loading = False

    def _on_field_change(self, field):
        self.state.active_field = field
        if self.engine.active_time is not None:
            self._on_time_change(self.engine.active_time)

    def _on_colormap_change(self, cmap):
        if self.engine.mesh:
            self._update_render(cmap=cmap)

    def _update_render(self, cmap: str = None):
        if self.engine.mesh is None:
            return
        self.plotter.clear()

        field = self.state.active_field
        cmap = cmap or self.state.get("colormap", "coolwarm")

        # Get scalar range
        if field in self.engine.mesh.array_names:
            arr = self.engine.mesh[field]
            vmin, vmax = float(arr.min()), float(arr.max())
            self.state.scalar_min = f"{vmin:.3e}"
            self.state.scalar_max = f"{vmax:.3e}"
        else:
            vmin = vmax = None

        self.plotter.add_mesh(
            self.engine.mesh,
            scalars=field if field in self.engine.mesh.array_names else None,
            cmap=cmap,
            clim=[vmin, vmax] if vmin is not None else None,
            show_edges=False,
        )
        self.plotter.add_axes()
        self.ctrl.view_update()

    def _reset_camera(self):
        self.plotter.reset_camera()
        self.ctrl.view_update()

    def _screenshot(self):
        path = f"screenshot_{self.state.active_case_id}_{self.state.active_time}.png"
        self.plotter.screenshot(path)
        self.state.status_msg = f"Screenshot saved: {path}"
