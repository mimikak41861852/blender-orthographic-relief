"""Manual Blender UI for the Orthographic Relief extension.

This package intentionally contains no MCP bridge, network listener, or background
service. All work starts from an explicit user action in Blender.
"""

from __future__ import annotations

import traceback

import bpy
from bpy.props import (
    BoolProperty,
    EnumProperty,
    FloatProperty,
    IntProperty,
    PointerProperty,
    StringProperty,
)

from . import pl_cut
from .normal_detail import NormalDetailSettings
from .core import (
    PREVIEW_OBJECT_NAME,
    apply_draft_angle_colors,
    clear_draft_angle_colors,
    generate_relief,
    quad_remesh_for_cad,
    refresh_relief_preview,
    remove_relief_preview,
)


_preview_request_id = 0


def _select_preview(preview) -> None:
    for selected in list(bpy.context.selected_objects):
        selected.select_set(False)
    preview.hide_set(False)
    preview.select_set(True)
    bpy.context.view_layer.objects.active = preview


def _normal_detail_parameters(settings, scene):
    if not settings.normal_detail_enabled:
        return None
    mm_per_unit = float(scene.unit_settings.scale_length) * 1000.0
    return NormalDetailSettings(settings.normal_base_blur, settings.normal_height,
                                mm_per_unit, settings.normal_image,
                                settings.normal_flip_green)


def _curve_fit_parameters(settings):
    if not settings.curve_fit or settings.normal_detail_enabled:
        return None
    return (settings.curve_center_u, settings.curve_center_v,
            settings.curve_radius_u, settings.curve_radius_v,
            settings.curve_strength, settings.curve_limit / 100.0)


def _refresh_preview_scene(scene):
    settings = scene.orthographic_relief_settings
    source = bpy.data.objects.get(settings.preview_source)
    if source is None or source.type != "MESH":
        raise ValueError("Select a source mesh and restart Live Preview")
    result = refresh_relief_preview(
        source_object=source.name,
        projection=settings.projection,
        preview_resolution=settings.preview_resolution,
        final_resolution=settings.resolution,
        fit_resolution_to_aspect=settings.fit_resolution_to_aspect,
        relief_height=settings.relief_height,
        base_thickness=settings.base_thickness,
        base_draft_angle=settings.base_draft_angle,
        silhouette_smooth=(2 if settings.silhouette_smooth and settings.spline_outline else settings.silhouette_smooth),
        outline_offset=settings.outline_offset_mm / (1000.0 * scene.unit_settings.scale_length),
        base_shape=settings.base_shape,
        margin=settings.margin,
        blur_radius=settings.blur_radius,
        edge_smooth=settings.edge_smooth,
        edge_smooth_radius=settings.edge_smooth_radius,
        edge_smooth_threshold=settings.edge_smooth_threshold / 100.0,
        edge_smooth_strength=settings.edge_smooth_strength,
        curve_fit=_curve_fit_parameters(settings),
        normal_detail=_normal_detail_parameters(settings, scene),
        depth_gamma=settings.depth_gamma,
        minimum_height=settings.minimum_height,
        corrective_smooth_factor=settings.smooth_factor,
        corrective_smooth_iterations=settings.smooth_iterations,
    )
    preview = bpy.data.objects[result["object_name"]]
    _select_preview(preview)
    settings.preview_status = (
        f"Live {result['resolution'][0]}x{result['resolution'][1]} | "
        f"{result['face_count']:,} faces"
    )
    return result


def _stop_preview_scene(scene, restore_selection=True):
    global _preview_request_id
    _preview_request_id += 1
    settings = scene.orthographic_relief_settings
    settings.preview_enabled = False
    source = bpy.data.objects.get(settings.preview_source)
    remove_relief_preview()
    if source is not None:
        source.hide_set(settings.preview_source_was_hidden)
        if restore_selection and not settings.preview_source_was_hidden:
            for selected in list(bpy.context.selected_objects):
                selected.select_set(False)
            source.select_set(True)
            bpy.context.view_layer.objects.active = source
    settings.preview_status = ""
    settings.preview_source = ""
    settings.preview_source_was_hidden = False


def _preview_setting_changed(self, context):
    global _preview_request_id
    if (
        context is None
        or bpy.app.background
        or not self.preview_enabled
        or not self.preview_auto_update
    ):
        return
    _preview_request_id += 1
    request_id = _preview_request_id
    scene_name = context.scene.name

    def refresh_after_debounce():
        if request_id != _preview_request_id:
            return None
        scene = bpy.data.scenes.get(scene_name)
        if scene is None:
            return None
        settings = getattr(scene, "orthographic_relief_settings", None)
        if settings is None or not settings.preview_enabled:
            return None
        try:
            _refresh_preview_scene(scene)
        except Exception as exc:
            traceback.print_exc()
            settings.preview_status = f"Preview error: {exc}"
        return None

    bpy.app.timers.register(refresh_after_debounce, first_interval=0.2)


class ORTHORELIEF_PG_Settings(bpy.types.PropertyGroup):
    output_name: StringProperty(
        name="Output Name",
        description="Leave empty to derive the name from the active mesh",
        default="",
    )
    projection: EnumProperty(
        name="View From",
        items=[
            ("Z", "+Z", "Project from +Z toward -Z"),
            ("-Z", "-Z", "Project from -Z toward +Z"),
            ("X", "+X", "Project from +X toward -X"),
            ("-X", "-X", "Project from -X toward +X"),
            ("Y", "+Y", "Project from +Y toward -Y"),
            ("-Y", "-Y", "Project from -Y toward +Y"),
            ("CAMERA", "Camera", "Use the active scene camera orientation"),
        ],
        default="Z",
        update=_preview_setting_changed,
    )
    resolution: IntProperty(
        name="Longest Axis",
        description="Height-field samples along the longest projected axis",
        default=512,
        min=8,
        max=1024,
        update=_preview_setting_changed,
    )
    fit_resolution_to_aspect: BoolProperty(
        name="Fit Resolution to Aspect",
        description=(
            "Reduce samples along the shorter projected axis to preserve detail "
            "while avoiding unnecessary geometry"
        ),
        default=True,
        update=_preview_setting_changed,
    )
    relief_height: FloatProperty(
        name="Relief Height",
        description="Maximum height above the front of the base",
        default=0.25,
        min=0.00001,
        unit="LENGTH",
        update=_preview_setting_changed,
    )
    base_thickness: FloatProperty(
        name="Base Thickness",
        default=0.1,
        min=0.00001,
        unit="LENGTH",
        update=_preview_setting_changed,
    )
    outline_offset_mm: FloatProperty(
        name="Outline Offset (mm)", description="Outward distance per side from the fitted spline. Holes shrink. Applied before base draft",
        default=0.0, min=0.0, soft_max=1.0, precision=3, step=1, update=_preview_setting_changed)
    spline_outline: BoolProperty(name="Spline Outline", default=False, update=_preview_setting_changed,
        description="Approximate each closed outline with a periodic cubic B-spline. Rounds sharp corners")
    silhouette_smooth: BoolProperty(
        name="Smooth Silhouette",
        description="Round pixel steps in the outline only. Disables Corrective Smooth",
        default=False, update=_preview_setting_changed,
    )
    base_draft_angle: FloatProperty(
        name="Base Draft Angle (°)",
        description="Degrees from vertical below the relief only. Widens the back and shrinks holes. Corrective Smooth disabled automatically",
        default=0, min=0, max=45, precision=3,
        update=_preview_setting_changed,
    )
    base_shape: EnumProperty(
        name="Base Shape",
        description="Choose whether the solid follows the projected source outline",
        items=[
            (
                "SILHOUETTE",
                "Source Silhouette",
                "Trim the base, back, and side wall to the projected source outline",
            ),
            (
                "RECTANGLE",
                "Rectangle",
                "Keep the original rectangular plaque around the relief",
            ),
        ],
        default="SILHOUETTE",
        update=_preview_setting_changed,
    )
    margin: FloatProperty(
        name="Margin",
        description="Fractional border around the projected source",
        default=0.05,
        min=0.0,
        max=1.0,
        subtype="FACTOR",
        update=_preview_setting_changed,
    )
    blur_radius: FloatProperty(
        name="Gaussian Blur",
        description="Blur radius in image pixels",
        default=1.25,
        min=0.0,
        max=64.0,
        update=_preview_setting_changed,
    )
    edge_smooth: BoolProperty(
        name="Edge-Preserving Height Smooth",
        description="Smooth height only, with a fixed silhouette; replaces Gaussian Blur and Corrective Smooth",
        default=False,
        update=_preview_setting_changed,
    )
    edge_smooth_radius: FloatProperty(
        name="Radius (px)",
        description="Smoothing scale in pixels at final resolution",
        default=1.5, min=0.5, max=4.0,
        update=_preview_setting_changed,
    )
    edge_smooth_threshold: FloatProperty(
        name="Protect Height Jumps (%)",
        description="Height differences at or above this percentage of relief height are not averaged; lower preserves more fine detail",
        default=4.0, min=0.1, max=100.0, soft_max=20.0,
        update=_preview_setting_changed,
    )
    edge_smooth_strength: FloatProperty(
        name="Strength",
        description="Blend the smoothed height with the original",
        default=0.7, min=0.0, max=1.0, subtype="FACTOR",
        update=_preview_setting_changed,
    )
    normal_detail_enabled: BoolProperty(
        name="Blur + Normal Detail",
        description="Smooth the base and turn the source's tangent normal texture into real Z detail",
        default=False, update=_preview_setting_changed,
    )
    normal_base_blur: FloatProperty(
        name="Base Blur (mm)", description="Gaussian radius on the projected source plane; in mm using the scene Unit Scale",
        default=.34, min=0, max=.8, precision=3, update=_preview_setting_changed,
    )
    normal_height: FloatProperty(
        name="Normal Height (mm)", description="Maximum displacement due to the normal map; in mm using the scene Unit Scale",
        default=.045, min=0, max=.10, precision=3, update=_preview_setting_changed,
    )
    normal_image: PointerProperty(
        name="Normal Map", description="Single non-color tangent normal image matching the source's active UV map",
        type=bpy.types.Image, update=_preview_setting_changed,
    )
    normal_flip_green: BoolProperty(
        name="DirectX (Flip Green)", description="Invert the normal map's green channel for DirectX textures",
        default=False, update=_preview_setting_changed,
    )
    curve_fit: BoolProperty(
        name="Local Surface Fit (Experimental)",
        description="Rebuild a smooth patch inside a selected ellipse without moving the outline; exports a linear 16-bit PNG when Save Images is on",
        default=False, update=_preview_setting_changed,
    )
    curve_center_u: FloatProperty(
        name="Center U", description="Horizontal center in the padded depth image, from the left",
        default=.5, min=0, max=1, precision=3, update=_preview_setting_changed,
    )
    curve_center_v: FloatProperty(
        name="Center V", description="Vertical center in the padded depth image, from the bottom",
        default=.5, min=0, max=1, precision=3, update=_preview_setting_changed,
    )
    curve_radius_u: FloatProperty(
        name="Radius U", description="Horizontal radius as a fraction of image width",
        default=.32, min=.01, max=.5, precision=3, update=_preview_setting_changed,
    )
    curve_radius_v: FloatProperty(
        name="Radius V", description="Vertical radius as a fraction of image height",
        default=.32, min=.01, max=.5, precision=3, update=_preview_setting_changed,
    )
    curve_strength: FloatProperty(
        name="Fit Strength", default=1.0, min=0, max=1, subtype="FACTOR",
        update=_preview_setting_changed,
    )
    curve_limit: FloatProperty(
        name="Max Change (% Height)", description="Limit how far the fitted height can move",
        default=5.0, min=.1, max=100, soft_max=15, update=_preview_setting_changed,
    )
    depth_gamma: FloatProperty(
        name="Depth Gamma",
        description="Adjust depth-to-height contrast",
        default=1.0,
        min=0.05,
        max=10.0,
        update=_preview_setting_changed,
    )
    minimum_height: FloatProperty(
        name="Minimum Height",
        description="Minimum normalized height inside the source silhouette",
        default=0.03,
        min=0.0,
        max=1.0,
        subtype="FACTOR",
        update=_preview_setting_changed,
    )
    smooth_factor: FloatProperty(
        name="Corrective Smooth",
        default=0.15,
        min=-10.0,
        max=10.0,
        update=_preview_setting_changed,
    )
    smooth_iterations: IntProperty(
        name="Smooth Iterations",
        default=2,
        min=0,
        max=200,
        update=_preview_setting_changed,
    )
    save_images: BoolProperty(
        name="Save PNG Images",
        description="Save the raw depth and blurred height images as PNG files",
        default=True,
    )
    output_directory: StringProperty(
        name="Image Directory",
        description="Directory for generated PNG images",
        default="//relief_output",
        subtype="DIR_PATH",
    )
    preview_resolution: IntProperty(
        name="Preview Resolution",
        description="Low-resolution longest axis used for responsive 3D preview",
        default=128,
        min=32,
        max=256,
        update=_preview_setting_changed,
    )
    preview_auto_update: BoolProperty(
        name="Auto Update",
        description="Refresh the preview after Margin, Blur, Gamma, or geometry changes",
        default=True,
        update=_preview_setting_changed,
    )
    preview_enabled: BoolProperty(default=False, options={"HIDDEN"})
    preview_source: StringProperty(default="", options={"HIDDEN"})
    preview_source_was_hidden: BoolProperty(default=False, options={"HIDDEN"})
    preview_status: StringProperty(default="", options={"HIDDEN"})
    quad_target_faces: IntProperty(
        name="Target Quad Faces",
        description="Approximate face count for the Rhino/SubD-friendly copy",
        default=20000,
        min=4,
        max=2000000,
    )
    quad_preserve_sharp: BoolProperty(
        name="Preserve Sharp Edges",
        description=(
            "Retain rim and back creases; the resulting unwelded boundary seams "
            "are intentional and can become creases with Rhino ToSubD"
        ),
        default=True,
    )
    quad_preserve_boundary: BoolProperty(
        name="Preserve Open Boundaries",
        description="Preserve boundary loops on open input meshes",
        default=False,
    )
    quad_use_symmetry: BoolProperty(
        name="Use Mesh Symmetry",
        description="Generate symmetric topology using the mesh symmetry settings",
        default=False,
    )
    quad_apply_modifiers: BoolProperty(
        name="Bake Modifiers",
        description="Bake Corrective Smooth and other modifiers into the remesh source",
        default=True,
    )
    quad_status: StringProperty(default="", options={"HIDDEN"})
    draft_pull_axis: EnumProperty(
        name="Pull Direction",
        description="Mold pull direction used for the draft angle check",
        items=[
            (
                "STORED",
                "Projection Direction",
                "Use the direction stored on the relief when it was generated (+Z by default)",
            ),
            ("Z", "+Z", "Pull along +Z"),
            ("-Z", "-Z", "Pull along -Z"),
            ("X", "+X", "Pull along +X"),
            ("-X", "-X", "Pull along -X"),
            ("Y", "+Y", "Pull along +Y"),
            ("-Y", "-Y", "Pull along -Y"),
        ],
        default="STORED",
    )
    draft_threshold: FloatProperty(
        name="Minimum Draft (deg)",
        description="Faces with less draft than this (in degrees) are marked insufficient",
        default=3.0,
        min=0.0,
        max=45.0,
    )
    draft_near_margin: FloatProperty(
        name="Near Band (deg)",
        description="Faces within this many degrees above the minimum are marked as borderline",
        default=2.0,
        min=0.0,
        max=45.0,
    )
    draft_exclude_side_walls: BoolProperty(
        name="Exclude Side Walls",
        description=(
            "Only grade the relief surface; side walls and the back (outside the "
            "ReliefSurface group) are shown in gray because silhouette walls are "
            "parallel to the pull direction by construction"
        ),
        default=True,
    )
    draft_status: StringProperty(default="", options={"HIDDEN"})


class ORTHORELIEF_OT_PreviewStart(bpy.types.Operator):
    bl_idname = "object.orthorelief_preview_start"
    bl_label = "Start Live Preview"
    bl_description = "Create a low-resolution relief and update it while settings change"
    bl_options = {"REGISTER"}

    @classmethod
    def poll(cls, context):
        active = context.active_object
        return (
            active is not None
            and active.type == "MESH"
            and not bool(active.get("relief_live_preview", False))
        )

    def execute(self, context):
        settings = context.scene.orthographic_relief_settings
        source = context.active_object
        settings.preview_source = source.name
        settings.preview_source_was_hidden = source.hide_get()
        settings.preview_enabled = True
        source.hide_set(True)
        try:
            result = _refresh_preview_scene(context.scene)
        except Exception as exc:
            traceback.print_exc()
            _stop_preview_scene(context.scene)
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        self.report(
            {"INFO"},
            f"Live preview: {result['resolution'][0]}x{result['resolution'][1]}",
        )
        return {"FINISHED"}


class ORTHORELIEF_OT_PreviewRefresh(bpy.types.Operator):
    bl_idname = "object.orthorelief_preview_refresh"
    bl_label = "Refresh Preview"
    bl_description = "Refresh the low-resolution relief preview now"
    bl_options = {"REGISTER"}

    @classmethod
    def poll(cls, context):
        settings = getattr(context.scene, "orthographic_relief_settings", None)
        return settings is not None and settings.preview_enabled

    def execute(self, context):
        try:
            _refresh_preview_scene(context.scene)
        except Exception as exc:
            traceback.print_exc()
            context.scene.orthographic_relief_settings.preview_status = (
                f"Preview error: {exc}"
            )
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        return {"FINISHED"}


class ORTHORELIEF_OT_PreviewStop(bpy.types.Operator):
    bl_idname = "object.orthorelief_preview_stop"
    bl_label = "Stop Preview"
    bl_description = "Remove the temporary preview and restore the source object"
    bl_options = {"REGISTER"}

    @classmethod
    def poll(cls, context):
        settings = getattr(context.scene, "orthographic_relief_settings", None)
        return settings is not None and settings.preview_enabled

    def execute(self, context):
        _stop_preview_scene(context.scene)
        return {"FINISHED"}


class ORTHORELIEF_OT_Generate(bpy.types.Operator):
    bl_idname = "object.generate_orthographic_relief"
    bl_label = "Generate Orthographic Relief"
    bl_description = (
        "Create a blurred solid height-field relief from the active mesh; "
        "the result has no undercuts along the selected projection"
    )
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        settings = getattr(context.scene, "orthographic_relief_settings", None)
        if settings is not None and settings.preview_enabled:
            source = bpy.data.objects.get(settings.preview_source)
            return source is not None and source.type == "MESH"
        return (
            context.active_object is not None
            and context.active_object.type == "MESH"
            and not bool(context.active_object.get("relief_live_preview", False))
        )

    def execute(self, context):
        settings = context.scene.orthographic_relief_settings
        source = (
            bpy.data.objects.get(settings.preview_source)
            if settings.preview_enabled
            else context.active_object
        )
        if settings.preview_enabled:
            _stop_preview_scene(context.scene)
        try:
            result = generate_relief(
                source_object=source.name,
                output_name=settings.output_name.strip() or None,
                projection=settings.projection,
                resolution_x=settings.resolution,
                resolution_y=settings.resolution,
                fit_resolution_to_aspect=settings.fit_resolution_to_aspect,
                relief_height=settings.relief_height,
                base_thickness=settings.base_thickness,
                base_draft_angle=settings.base_draft_angle,
                silhouette_smooth=(2 if settings.silhouette_smooth and settings.spline_outline else settings.silhouette_smooth),
                outline_offset=settings.outline_offset_mm / (1000.0 * context.scene.unit_settings.scale_length),
                base_shape=settings.base_shape,
                margin=settings.margin,
                blur_radius=settings.blur_radius,
                edge_smooth=settings.edge_smooth,
                edge_smooth_radius=settings.edge_smooth_radius,
                edge_smooth_threshold=settings.edge_smooth_threshold / 100.0,
                edge_smooth_strength=settings.edge_smooth_strength,
                curve_fit=_curve_fit_parameters(settings),
                normal_detail=_normal_detail_parameters(settings, context.scene),
                depth_gamma=settings.depth_gamma,
                minimum_height=settings.minimum_height,
                corrective_smooth_factor=settings.smooth_factor,
                corrective_smooth_iterations=settings.smooth_iterations,
                save_images=settings.save_images,
                output_directory=settings.output_directory,
            )
        except Exception as exc:
            traceback.print_exc()
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}

        self.report({"INFO"}, f"Created {result['object_name']}")
        return {"FINISHED"}


class ORTHORELIEF_OT_CADQuadRemesh(bpy.types.Operator):
    bl_idname = "object.orthorelief_cad_quad_remesh"
    bl_label = "Create CAD Quad Copy"
    bl_description = (
        "Duplicate the active mesh and rebuild it as a lower-density all-quad "
        "mesh for Rhino SubD/NURBS conversion; retained creases may be open seams"
    )
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return (
            context.active_object is not None
            and context.active_object.type == "MESH"
            and not bool(context.active_object.get("relief_live_preview", False))
        )

    def execute(self, context):
        settings = context.scene.orthographic_relief_settings
        source = context.active_object
        settings.quad_status = ""

        try:
            result = quad_remesh_for_cad(
                source_object=source.name,
                target_faces=settings.quad_target_faces,
                preserve_sharp=settings.quad_preserve_sharp,
                preserve_boundary=settings.quad_preserve_boundary,
                use_mesh_symmetry=settings.quad_use_symmetry,
                apply_modifiers=settings.quad_apply_modifiers,
            )
        except Exception as exc:
            traceback.print_exc()
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}

        if not result["subd_safe"]:
            self.report(
                {"WARNING"},
                f"Created {result['object_name']}, but topology validation found issues",
            )
        else:
            message = (
                f"Created {result['object_name']}: {result['face_count']:,} quads, "
                f"coverage p95 {result['coverage_p95']:.6g}"
            )
            if result["boundary_edge_count"]:
                message += (
                    f"; {result['boundary_edge_count']:,} intentional crease "
                    "boundary edges"
                )
            else:
                message += "; closed manifold"
            self.report({"INFO"}, message)
        return {"FINISHED"}


_DRAFT_PULL_VECTORS = {
    "Z": (0.0, 0.0, 1.0),
    "-Z": (0.0, 0.0, -1.0),
    "X": (1.0, 0.0, 0.0),
    "-X": (-1.0, 0.0, 0.0),
    "Y": (0.0, 1.0, 0.0),
    "-Y": (0.0, -1.0, 0.0),
}


class ORTHORELIEF_OT_DraftAngleApply(bpy.types.Operator):
    bl_idname = "object.orthorelief_draft_angle_apply"
    bl_label = "Apply Draft Angle Colors"
    bl_description = (
        "Color-code the active mesh by draft angle relative to the mold pull "
        "direction: green is sufficient, yellow is borderline, red is below "
        "the minimum, and magenta is an undercut risk"
    )
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return context.active_object is not None and context.active_object.type == "MESH"

    def execute(self, context):
        settings = context.scene.orthographic_relief_settings
        pull_direction = _DRAFT_PULL_VECTORS.get(settings.draft_pull_axis)
        try:
            result = apply_draft_angle_colors(
                target_object=context.active_object.name,
                pull_direction=pull_direction,
                threshold_degrees=settings.draft_threshold,
                near_margin_degrees=settings.draft_near_margin,
                exclude_side_walls=settings.draft_exclude_side_walls,
            )
        except Exception as exc:
            traceback.print_exc()
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}

        counts = result["counts"]
        settings.draft_status = (
            f"OK {counts['OK']:,} | near {counts['NEAR']:,} | "
            f"low {counts['LOW']:,} | undercut {counts['UNDERCUT']:,}"
        )
        if result["min_draft_degrees"] is not None:
            settings.draft_status += f" | min {result['min_draft_degrees']:.1f} deg"
        self.report({"INFO"}, f"Draft angle colors applied to {result['object_name']}")
        return {"FINISHED"}


class ORTHORELIEF_OT_DraftAngleClear(bpy.types.Operator):
    bl_idname = "object.orthorelief_draft_angle_clear"
    bl_label = "Clear Draft Angle Colors"
    bl_description = "Remove the draft angle color attribute and its display material"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return context.active_object is not None and context.active_object.type == "MESH"

    def execute(self, context):
        settings = context.scene.orthographic_relief_settings
        try:
            clear_draft_angle_colors(target_object=context.active_object.name)
        except Exception as exc:
            traceback.print_exc()
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        settings.draft_status = ""
        self.report({"INFO"}, "Draft angle colors cleared")
        return {"FINISHED"}


class ORTHORELIEF_PT_MainPanel(bpy.types.Panel):
    bl_label = "Orthographic Relief"
    bl_idname = "ORTHORELIEF_PT_main"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Relief"

    def draw(self, context):
        layout = self.layout
        settings = context.scene.orthographic_relief_settings
        active = context.active_object
        source_name = (
            settings.preview_source
            if settings.preview_enabled
            else active.name if active and active.type == "MESH" else "Select a mesh"
        )

        source_box = layout.box()
        source_box.label(
            text=f"Source: {source_name}",
            icon="MESH_DATA",
        )
        source_box.prop(settings, "output_name")
        source_box.prop(settings, "projection")

        image_box = layout.box()
        image_box.label(text="Depth Image", icon="IMAGE_DATA")
        image_box.prop(settings, "resolution")
        image_box.prop(settings, "fit_resolution_to_aspect")
        maximum_vertices = settings.resolution * settings.resolution
        if settings.base_shape == "SILHOUETTE":
            maximum_vertices *= 2
        else:
            maximum_vertices += 4
        image_box.label(text=f"Maximum vertices: {maximum_vertices:,}")
        if settings.resolution > 768:
            image_box.label(text="High memory usage; generation may take time", icon="ERROR")
        image_box.prop(settings, "margin")
        detail = layout.box()
        detail.prop(settings, "normal_detail_enabled")
        if settings.normal_detail_enabled:
            detail.template_ID(settings, "normal_image", open="image.open")
            detail.prop(settings, "normal_base_blur", slider=True)
            detail.prop(settings, "normal_height", slider=True)
            detail.prop(settings, "normal_flip_green")
            detail.label(text="mm follow the scene Unit Scale")
            if not settings.normal_image:
                detail.label(text="No normal image: blur only", icon="INFO")
        if not settings.normal_detail_enabled:
            image_box.prop(settings, "edge_smooth")
        if settings.edge_smooth and not settings.normal_detail_enabled:
            image_box.prop(settings, "edge_smooth_radius")
            image_box.prop(settings, "edge_smooth_threshold")
            image_box.prop(settings, "edge_smooth_strength")
        elif not settings.curve_fit and not settings.normal_detail_enabled:
            image_box.prop(settings, "blur_radius")
        image_box.prop(settings, "depth_gamma")
        image_box.prop(settings, "minimum_height")

        if not settings.normal_detail_enabled:
            fit_box = layout.box()
            fit_box.prop(settings, "curve_fit")
        if settings.curve_fit and not settings.normal_detail_enabled:
            fit_box.label(text="Keep the ellipse inside the silhouette and away from detail")
            row = fit_box.row(align=True)
            row.prop(settings, "curve_center_u")
            row.prop(settings, "curve_center_v")
            row = fit_box.row(align=True)
            row.prop(settings, "curve_radius_u")
            row.prop(settings, "curve_radius_v")
            fit_box.prop(settings, "curve_strength")
            fit_box.prop(settings, "curve_limit")

        preview_box = layout.box()
        preview_box.label(text="Live 3D Preview", icon="HIDE_OFF")
        preview_box.prop(settings, "preview_resolution")
        preview_box.prop(settings, "preview_auto_update")
        if settings.preview_enabled:
            row = preview_box.row(align=True)
            row.operator(
                "object.orthorelief_preview_refresh",
                text="Refresh",
                icon="FILE_REFRESH",
            )
            row.operator(
                "object.orthorelief_preview_stop",
                text="Stop",
                icon="CANCEL",
            )
            if settings.preview_status:
                preview_box.label(text=settings.preview_status, icon="INFO")
        else:
            preview_box.operator(
                "object.orthorelief_preview_start",
                text="Start Live Preview",
                icon="PLAY",
            )
        if settings.edge_smooth or settings.curve_fit or settings.normal_detail_enabled:
            preview_box.label(text="Check fine details at final resolution", icon="INFO")
        else:
            preview_box.label(text="Margin / Blur / Gamma update after 0.2 s", icon="INFO")

        geometry_box = layout.box()
        geometry_box.label(text="Relief Geometry", icon="MOD_DISPLACE")
        geometry_box.prop(settings, "base_shape")
        geometry_box.prop(settings, "relief_height")
        geometry_box.prop(settings, "base_thickness")
        geometry_box.prop(settings, "base_draft_angle")
        if settings.base_shape == 'SILHOUETTE':
            geometry_box.prop(settings, "silhouette_smooth")
            if settings.silhouette_smooth:
                geometry_box.prop(settings, "spline_outline")
                if settings.spline_outline:
                    geometry_box.prop(settings, "outline_offset_mm", slider=True)
                    geometry_box.label(text="Per side after fitting • holes shrink")
        if settings.base_draft_angle:
            geometry_box.label(text="Base only • back expands, holes shrink")
            geometry_box.label(text="Corrective Smooth disabled for draft")
        if not settings.edge_smooth and not settings.curve_fit and not settings.normal_detail_enabled:
            geometry_box.prop(settings, "smooth_factor")
            geometry_box.prop(settings, "smooth_iterations")

        output_box = layout.box()
        output_box.prop(settings, "save_images")
        column = output_box.column()
        column.enabled = settings.save_images
        column.prop(settings, "output_directory")

        layout.operator(
            "object.generate_orthographic_relief",
            text="Generate Relief",
            icon="MOD_DISPLACE",
        )
        layout.label(text="Undercut-free along the selected view direction", icon="INFO")

        pl_cut.draw_panel(layout, context)

        draft_box = layout.box()
        draft_box.label(text="Draft Angle (Mold Release)", icon="COLOR")
        draft_box.prop(settings, "draft_pull_axis")
        draft_box.prop(settings, "draft_threshold")
        draft_box.prop(settings, "draft_near_margin")
        draft_box.prop(settings, "draft_exclude_side_walls")
        row = draft_box.row(align=True)
        row.operator(
            "object.orthorelief_draft_angle_apply",
            text="Apply Colors",
            icon="CHECKMARK",
        )
        row.operator(
            "object.orthorelief_draft_angle_clear",
            text="Clear",
            icon="X",
        )
        draft_box.label(text="Green OK / yellow near / red low / magenta undercut", icon="INFO")
        if settings.draft_status:
            draft_box.label(text=settings.draft_status, icon="INFO")

        quad_box = layout.box()
        quad_box.label(text="CAD / Rhino Quad Mesh", icon="MESH_GRID")
        quad_box.prop(settings, "quad_target_faces")
        quad_box.prop(settings, "quad_preserve_sharp")
        if settings.quad_preserve_sharp:
            quad_box.label(text="Open seams become Rhino SubD creases", icon="INFO")
        else:
            quad_box.label(text="Sharp seams off: prefer a closed solid", icon="INFO")
        quad_box.prop(settings, "quad_apply_modifiers")
        quad_box.prop(settings, "quad_preserve_boundary")
        quad_box.prop(settings, "quad_use_symmetry")
        quad_box.operator(
            "object.orthorelief_cad_quad_remesh",
            text="Create Native CAD Quad Copy",
            icon="MOD_REMESH",
        )
        if settings.quad_status:
            quad_box.label(text=settings.quad_status, icon="INFO")
        quad_box.label(text="Rhino: OBJ > ToSubD > ToNURBS > STEP", icon="INFO")


CLASSES = (
    ORTHORELIEF_PG_Settings,
    ORTHORELIEF_OT_PreviewStart,
    ORTHORELIEF_OT_PreviewRefresh,
    ORTHORELIEF_OT_PreviewStop,
    ORTHORELIEF_OT_Generate,
    ORTHORELIEF_OT_CADQuadRemesh,
    ORTHORELIEF_OT_DraftAngleApply,
    ORTHORELIEF_OT_DraftAngleClear,
    ORTHORELIEF_PT_MainPanel,
)


def register():
    pl_cut.register()
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.Scene.orthographic_relief_settings = PointerProperty(
        type=ORTHORELIEF_PG_Settings
    )


def unregister():
    pl_cut.unregister()
    global _preview_request_id
    _preview_request_id += 1
    for scene in bpy.data.scenes:
        settings = getattr(scene, "orthographic_relief_settings", None)
        if settings is not None and settings.preview_enabled:
            _stop_preview_scene(scene, restore_selection=False)
    remove_relief_preview()
    del bpy.types.Scene.orthographic_relief_settings
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
