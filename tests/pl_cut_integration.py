"""Run with Blender --background --python-exit-code 1 --python this file."""

import pathlib
import sys
import tempfile

import bmesh
import bpy


REPOSITORY = pathlib.Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPOSITORY / folder) for folder in ("blender_extension", "blender_addon")]

import orthographic_relief
import relief_mcp


def cube(name, z, size):
    bpy.ops.mesh.primitive_cube_add(size=size, location=(0.1, 0.2, z))
    source = bpy.context.active_object
    source.name = name
    return source


def inspect_obj(path, height, loop=False):
    rows = [line.split() for line in path.read_text().splitlines()]
    vertices = [tuple(map(float, row[1:])) for row in rows if row[0] == "v"]
    assert vertices and min(v[2] for v in vertices) >= height - 1e-6
    if loop:
        assert all(abs(v[2] - height) <= 1e-6 for v in vertices)
        assert not any(row[0] == "f" for row in rows)
        return [tuple(map(int, row[1:])) for row in rows if row[0] == "l"]
    assert any(row[0] == "f" for row in rows)
    assert not any(row[0] == "l" for row in rows)
    return vertices


def check_operator(addon, folder):
    addon.register()
    try:
        pl_cut = addon.pl_cut
        operator = getattr(bpy.ops.object, pl_cut.OPERATOR.split(".")[1])
        settings = getattr(bpy.context.scene, pl_cut.SETTINGS)
        assert settings.height_mode == "Z" and abs(settings.voxel_size - 0.005) < 1e-8
        settings.directory = str(folder)
        settings.voxel_remesh = False
        source = cube("金型 PL", 2.0, 2.0)
        source.scale.z = 0.5
        settings.z = 2.0
        assert operator() == {"FINISHED"}
        result = bpy.context.active_object
        assert result != source and len(source.data.polygons) == 6
        assert len(result.data.polygons) == 5
        assert result["pl_cut_loop_count"] == 1
        assert result["pl_cut_loop_vertex_count"] == 4
        assert list(result["pl_cut_loop_vertex_counts"]) == [4]
        assert result["pl_cut_max_plane_distance"] == 0.0
        assert not settings.warning
        inspect_obj(folder / "金型 PL_front.obj", 2.0)
        lines = inspect_obj(folder / "金型 PL_pl_loop.obj", 2.0, loop=True)
        assert lines == [(1, 2, 3, 4, 1)]

        source = cube("Voxel", 0.08, 0.08)
        settings.voxel_remesh = True
        settings.height_mode = "CURSOR"
        settings.export_loop = False
        bpy.context.scene.cursor.location.z = 0.08
        assert operator() == {"FINISHED"}
        result = bpy.context.active_object
        assert len(result.data.polygons) > 6
        assert result["pl_cut_loop_count"] == 1
        inspect_obj(folder / "Voxel_front.obj", 0.08)
        assert not (folder / "Voxel_pl_loop.obj").exists()

        source = cube("Selected", 3.0, 2.0)
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.context.tool_settings.mesh_select_mode = (False, True, False)
        bpy.ops.mesh.select_all(action="DESELECT")
        bm = bmesh.from_edit_mesh(source.data)
        cut = bmesh.ops.bisect_plane(
            bm, geom=[*bm.verts, *bm.edges, *bm.faces], dist=0.0,
            plane_co=(0, 0, 0.25), plane_no=(0, 0, 1),
        )
        for element in cut["geom_cut"]:
            if isinstance(element, bmesh.types.BMEdge):
                element.select_set(True)
        bmesh.update_edit_mesh(source.data)
        settings.height_mode = "EDGE_LOOP"
        settings.voxel_remesh = False
        settings.export_loop = True
        assert operator() == {"FINISHED"}
        assert bpy.context.active_object == source and source.mode == "EDIT"
        bpy.ops.object.mode_set(mode="OBJECT")
        inspect_obj(folder / "Selected_front.obj", 3.25)
        assert bpy.data.objects["Selected_front"]["pl_cut_height"] == 3.25

        other = cube("Second", 3.0, 2.0)
        other.location.x = 4.0
        source.select_set(True)
        bpy.ops.object.join()
        settings.height_mode = "Z"
        settings.z = 3.25
        assert operator() == {"FINISHED"}
        result = bpy.context.active_object
        assert result["pl_cut_loop_count"] == 2 and settings.warning
        assert len(inspect_obj(folder / "Second_pl_loop.obj", 3.25, loop=True)) == 2

        settings.z = 10.0
        before = (folder / "Second_front.obj").read_bytes()
        object_count = len(bpy.data.objects)
        try:
            operator()
        except RuntimeError as exc:
            assert "No surface remains" in str(exc)
        else:
            raise AssertionError("A cut above the entire mesh must fail")
        assert len(bpy.data.objects) == object_count
        assert (folder / "Second_front.obj").read_bytes() == before

        source = cube("Open Top", 0.0, 2.0)
        bm = bmesh.new()
        try:
            bm.from_mesh(source.data)
            top = max(bm.faces, key=lambda face: face.calc_center_median().z)
            bmesh.ops.delete(bm, geom=[top], context="FACES_ONLY")
            bm.to_mesh(source.data)
        finally:
            bm.free()
        settings.z = 0.0
        assert operator() == {"FINISHED"}
        result = bpy.context.active_object
        assert result["pl_cut_loop_count"] == 2 and settings.warning
        assert result["pl_cut_max_plane_distance"] == 1.0
        assert len(inspect_obj(folder / "Open Top_pl_loop.obj", 0.0, loop=True)) == 1

        cube("Above PL", 2.0, 1.0)
        assert operator() == {"FINISHED"}
        assert bpy.context.active_object["pl_cut_loop_count"] == 0 and settings.warning
        assert "N/A" in settings.status
    finally:
        addon.unregister()


if __name__ == "__main__":
    for addon in (orthographic_relief, relief_mcp):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        with tempfile.TemporaryDirectory() as directory:
            check_operator(addon, pathlib.Path(directory))
        print("PL_CUT_OK", addon.__name__)
