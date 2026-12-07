"""World-Z parting-line cut and Rhino OBJ export."""

import re
from pathlib import Path
from shutil import copy2
from tempfile import TemporaryDirectory

import bmesh
import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, PointerProperty, StringProperty


IS_MCP = __package__ == "relief_mcp"
SETTINGS = "relief_mcp_pl_settings" if IS_MCP else "orthographic_relief_pl_settings"
OPERATOR = "object.relief_mcp_pl_cut_export" if IS_MCP else "object.orthorelief_pl_cut_export"
PL_TOLERANCE = 1e-6


def closed_loops(edges):
    """Return ordered cycles and count boundary edges outside simple cycles."""
    neighbors = {}
    for a, b in edges:
        neighbors.setdefault(a, []).append(b)
        neighbors.setdefault(b, []).append(a)

    visited = set()
    loops = []
    invalid_edges = 0
    for start in neighbors:
        if start in visited:
            continue
        component = {start}
        pending = [start]
        while pending:
            for vertex in neighbors[pending.pop()]:
                if vertex not in component:
                    component.add(vertex)
                    pending.append(vertex)
        visited.update(component)
        if any(len(neighbors[vertex]) != 2 for vertex in component):
            invalid_edges += sum(len(neighbors[vertex]) for vertex in component) // 2
            continue
        loop = [start]
        previous, current = start, min(neighbors[start])
        while current != start:
            loop.append(current)
            a, b = neighbors[current]
            previous, current = current, b if a == previous else a
        loops.append(loop)
    return loops, invalid_edges


def selected_loop_height(source):
    if source.mode == "EDIT":
        mesh = bmesh.from_edit_mesh(source.data)
        mesh.verts.ensure_lookup_table()
        mesh.verts.index_update()
        edges = [tuple(v.index for v in edge.verts) for edge in mesh.edges if edge.select]
        vertices = mesh.verts
    else:
        edges = [tuple(edge.vertices) for edge in source.data.edges if edge.select]
        vertices = source.data.vertices

    loops, invalid_edges = closed_loops(edges)
    if len(loops) != 1 or invalid_edges:
        raise ValueError("Select exactly one closed edge loop")
    loop = loops[0]
    return sum((source.matrix_world @ vertices[i].co).z for i in loop) / len(loop)


def bisect_open(mesh, height):
    bm = bmesh.new()
    try:
        bm.from_mesh(mesh)
        bmesh.ops.bisect_plane(
            bm,
            geom=[*bm.verts, *bm.edges, *bm.faces],
            dist=0.0,
            plane_co=(0.0, 0.0, height),
            plane_no=(0.0, 0.0, 1.0),
            clear_inner=True,
        )
        if not bm.faces:
            raise ValueError("No surface remains at this PL height")
        loose = [vert for vert in bm.verts if not vert.link_faces]
        bmesh.ops.delete(bm, geom=loose, context="VERTS")
        for edge in list(bm.edges):
            if edge.is_wire:
                bm.edges.remove(edge)
        bm.normal_update()
        bm.verts.index_update()
        boundary = [tuple(v.index for v in edge.verts) for edge in bm.edges if edge.is_boundary]
        bm.to_mesh(mesh)
        mesh.update()
        return boundary
    finally:
        bm.free()


def write_obj(path, vertices, records, record_type):
    # Use world XYZ directly so the PL remains horizontal in Z-up CAD.
    with path.open("w", encoding="utf-8", newline="\n") as stream:
        stream.write("# Orthographic Relief PL Cut & Export\n")
        for co in vertices:
            stream.write(f"v {co.x:.9g} {co.y:.9g} {co.z:.9g}\n")
        for indices in records:
            stream.write(record_type + " " + " ".join(str(i + 1) for i in indices) + "\n")


def export_obj(folder, name, mesh, loops, export_loop):
    # Write both payloads before replacing any existing output.
    with TemporaryDirectory(dir=folder) as staging_dir:
        staging = Path(staging_dir)
        front = staging / f"{name}_front.obj"
        write_obj(front, (v.co for v in mesh.vertices), (p.vertices for p in mesh.polygons), "f")
        files = [front]
        if export_loop:
            outline = staging / f"{name}_pl_loop.obj"
            vertices = []
            polylines = []
            for loop in loops:
                offset = len(vertices)
                vertices.extend(mesh.vertices[i].co for i in loop)
                polylines.append([*range(offset, len(vertices)), offset])
            write_obj(outline, vertices, polylines, "l")
            files.append(outline)

        backups = {}
        for path in files:
            destination = folder / path.name
            if destination.is_dir():
                raise IsADirectoryError(f"OBJ path is a directory: {destination}")
            if destination.exists() or destination.is_symlink():
                backup = staging / (path.name + ".backup")
                copy2(destination, backup, follow_symlinks=False)
                backups[destination] = backup

        replaced = []
        try:
            for path in files:
                destination = folder / path.name
                path.replace(destination)
                replaced.append(destination)
        except OSError:
            for destination in reversed(replaced):
                if destination in backups:
                    backups[destination].replace(destination)
                else:
                    destination.unlink()
            raise


def cut_and_export(context, source, settings, height, folder):
    depsgraph = context.evaluated_depsgraph_get()
    evaluated = source.evaluated_get(depsgraph)
    mesh = bpy.data.meshes.new_from_object(evaluated, depsgraph=depsgraph)
    result = None
    try:
        mesh.transform(evaluated.matrix_world)
        if evaluated.matrix_world.to_3x3().determinant() < 0.0:
            mesh.flip_normals()
        name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", source.name)
        result = bpy.data.objects.new(source.name + "_front", mesh)
        context.collection.objects.link(result)
        if settings.voxel_remesh:
            mesh.remesh_voxel_size = settings.voxel_size
            with context.temp_override(object=result, active_object=result):
                if bpy.ops.object.voxel_remesh() != {"FINISHED"}:
                    raise ValueError("Voxel remesh did not finish")
            mesh = result.data

        loops, invalid_edges = closed_loops(bisect_open(mesh, height))
        deviations = [max(abs(mesh.vertices[i].co.z - height) for i in loop) for loop in loops]
        # Account for the float32 precision of Blender vertex positions.
        tolerance = max(PL_TOLERANCE, abs(height) * 2e-7)
        pl_loops = [loop for loop, distance in zip(loops, deviations) if distance <= tolerance]
        result["pl_cut_height"] = height
        result["pl_cut_loop_count"] = len(loops)
        result["pl_cut_loop_vertex_count"] = sum(map(len, loops))
        if loops:
            result["pl_cut_loop_vertex_counts"] = [len(loop) for loop in loops]
        result["pl_cut_max_plane_distance"] = max(deviations, default=0.0)
        result["pl_cut_invalid_boundary_edges"] = invalid_edges
        export_obj(folder, name, mesh, pl_loops, settings.export_loop)
        return result, len(loops) != 1 or bool(invalid_edges) or len(pl_loops) != len(loops)
    except Exception:
        if result is not None:
            bpy.data.objects.remove(result, do_unlink=True)
        if mesh.users == 0:
            bpy.data.meshes.remove(mesh)
        raise


class ReliefPLSettings(bpy.types.PropertyGroup):
    voxel_remesh: BoolProperty(name="Voxel Remesh", default=True)
    voxel_size: FloatProperty(name="Voxel Size", default=0.005, min=0.000001, precision=6)
    height_mode: EnumProperty(
        name="PL Height From",
        items=(
            ("Z", "Z Value", "Enter a world Z coordinate"),
            ("EDGE_LOOP", "Selected Edge Loop", "Average world Z of one selected closed edge loop"),
            ("CURSOR", "3D Cursor", "Use the 3D cursor's world Z coordinate"),
        ),
        default="Z",
    )
    z: FloatProperty(name="World Z", precision=6)
    export_loop: BoolProperty(name="Export PL Loop OBJ", default=True)
    directory: StringProperty(name="Export Folder", subtype="DIR_PATH")
    status: StringProperty(options={"SKIP_SAVE"})
    warning: BoolProperty(options={"SKIP_SAVE"})


class ReliefPLOperator(bpy.types.Operator):
    bl_idname = OPERATOR
    bl_label = "PL Cut & Export"
    bl_description = "Cut a copy of the active mesh at the parting line and export OBJ files"
    bl_options = {"UNDO"}

    @classmethod
    def poll(cls, context):
        source = context.active_object
        return (
            source is not None and source.type == "MESH" and source.mode in {"OBJECT", "EDIT"}
        )

    def execute(self, context):
        source = context.active_object
        settings = getattr(context.scene, SETTINGS)
        settings.status = ""
        settings.warning = False
        was_editing = source.mode == "EDIT"
        try:
            if not settings.directory.strip():
                raise ValueError("Choose an export folder")
            folder = Path(bpy.path.abspath(settings.directory)).expanduser()
            if not folder.is_dir():
                raise ValueError("The export folder must be an existing directory")
            if settings.height_mode == "EDGE_LOOP":
                height = selected_loop_height(source)
            elif settings.height_mode == "CURSOR":
                height = context.scene.cursor.location.z
            else:
                height = settings.z
            if was_editing:
                bpy.ops.object.mode_set(mode="OBJECT")
            result, warning = cut_and_export(context, source, settings, height, folder)
        except (ValueError, OSError, RuntimeError) as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        finally:
            if was_editing and source.mode != "EDIT":
                bpy.ops.object.mode_set(mode="EDIT")

        if not was_editing:
            for obj in context.selected_objects:
                obj.select_set(False)
            result.select_set(True)
            context.view_layer.objects.active = result

        settings.warning = warning
        maximum = f'{result["pl_cut_max_plane_distance"]:.6g}' if result["pl_cut_loop_count"] else "N/A"
        settings.status = (
            f'{result["pl_cut_loop_count"]} loops / '
            f'{result["pl_cut_loop_vertex_count"]} vertices / '
            f"max distance {maximum}"
        )
        message = settings.status
        if warning:
            message += " (expected one planar loop with no open or branched boundaries)"
        self.report({"WARNING"} if warning else {"INFO"}, message)
        return {"FINISHED"}


def draw_panel(layout, context):
    settings = getattr(context.scene, SETTINGS)
    box = layout.box()
    box.prop(settings, "voxel_remesh")
    row = box.row()
    row.enabled = settings.voxel_remesh
    row.prop(settings, "voxel_size")
    box.prop(settings, "height_mode")
    if settings.height_mode == "Z":
        box.prop(settings, "z")
    box.prop(settings, "directory")
    box.prop(settings, "export_loop")
    box.operator(OPERATOR, icon="EXPORT")
    if settings.status:
        box.label(text=settings.status, icon="ERROR" if settings.warning else "INFO")


def register():
    # Names must be distinct when both packages are present in Blender.
    prefix = "RELIEFMCP" if IS_MCP else "ORTHORELIEF"
    ReliefPLSettings.__name__ = f"{prefix}_PG_PLCutSettings"
    ReliefPLOperator.__name__ = f"{prefix}_OT_PLCutExport"
    bpy.utils.register_class(ReliefPLSettings)
    bpy.utils.register_class(ReliefPLOperator)
    setattr(bpy.types.Scene, SETTINGS, PointerProperty(type=ReliefPLSettings))


def unregister():
    delattr(bpy.types.Scene, SETTINGS)
    bpy.utils.unregister_class(ReliefPLOperator)
    bpy.utils.unregister_class(ReliefPLSettings)
