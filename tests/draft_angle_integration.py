"""Integration test for the draft-angle visualization and PNG content.

Covers two things:
- The saved Depth / Blurred PNGs must contain real pixel data (regression
  test for the bug where setting the image color space after writing pixels
  discarded the buffer and produced empty black PNGs).
- The draft-angle operators must create a corner ``DraftAngle`` color
  attribute with a plausible distribution: flat top faces grade OK, steep
  surface slopes grade lower, and side walls are excluded (gray) unless the
  exclusion toggle is off, in which case they grade as insufficient draft.

Run: blender --background --python tests/draft_angle_integration.py
Set RELIEF_TEST_ARTIFACTS to retain artifacts in a chosen directory.
"""

import hashlib
import json
import math
import os
import pathlib
import sys
import tempfile

import bpy
import numpy as np


REPOSITORY = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPOSITORY / "blender_extension"))

import orthographic_relief  # noqa: E402
from orthographic_relief import core  # noqa: E402


ARTIFACTS = None

CATEGORY_COLORS = {
    "OK": (0.15, 0.75, 0.25),
    "NEAR": (0.95, 0.80, 0.10),
    "LOW": (0.90, 0.10, 0.10),
    "UNDERCUT": (0.85, 0.10, 0.85),
    "EXCLUDED": (0.45, 0.45, 0.45),
}


def classify(rgb):
    best_name, best_distance = None, 1e9
    for name, color in CATEGORY_COLORS.items():
        distance = sum((a - b) ** 2 for a, b in zip(rgb, color))
        if distance < best_distance:
            best_name, best_distance = name, distance
    assert best_distance < 0.01, f"Unrecognized loop color {rgb}"
    return best_name


def face_categories(obj):
    """Classify every polygon by its first loop's DraftAngle color."""
    attribute = obj.data.color_attributes.get(core.DRAFT_COLOR_ATTRIBUTE)
    assert attribute is not None, "DraftAngle color attribute is missing"
    assert attribute.domain == "CORNER", attribute.domain
    assert attribute.data_type == "FLOAT_COLOR", attribute.data_type
    colors = np.empty(len(obj.data.loops) * 4, dtype=np.float32)
    attribute.data.foreach_get("color", colors)
    colors = colors.reshape(-1, 4)
    categories = []
    for polygon in obj.data.polygons:
        loop_index = polygon.loop_indices[0]
        categories.append(classify(colors[loop_index, :3]))
    return categories


def main():
    report = {"blender": bpy.app.version_string}
    orthographic_relief.register()
    try:
        # --- source: squashed UV sphere with deterministic bumps -----------
        bpy.ops.mesh.primitive_uv_sphere_add(segments=48, ring_count=32, radius=1.0)
        source = bpy.context.active_object
        source.name = "DraftTestSource"
        for vertex in source.data.vertices:
            bump = 0.06 * math.sin(5.0 * vertex.co.x) * math.cos(4.0 * vertex.co.y)
            vertex.co.z = vertex.co.z * 0.55 + bump * max(0.0, vertex.co.z)
        source.data.update()
        bpy.context.view_layer.update()

        # --- generate a relief with PNG output ------------------------------
        settings = bpy.context.scene.orthographic_relief_settings
        settings.output_name = "DraftTestRelief"
        settings.projection = "Z"
        settings.resolution = 128
        settings.fit_resolution_to_aspect = True
        settings.base_shape = "SILHOUETTE"
        settings.relief_height = 0.5
        settings.base_thickness = 0.1
        settings.blur_radius = 0.75
        settings.save_images = True
        settings.output_directory = str(ARTIFACTS)
        source.select_set(True)
        bpy.context.view_layer.objects.active = source
        status = bpy.ops.object.generate_orthographic_relief()
        assert status == {"FINISHED"}, status
        relief = bpy.data.objects["DraftTestRelief"]
        report["relief"] = {
            "vertices": len(relief.data.vertices),
            "faces": len(relief.data.polygons),
        }

        # --- PNG regression: saved images must not be empty ------------------
        depth_path = ARTIFACTS / "DraftTestRelief_Depth.png"
        blurred_path = ARTIFACTS / "DraftTestRelief_Blurred.png"
        assert depth_path.exists() and blurred_path.exists()
        depth_hash = hashlib.md5(depth_path.read_bytes()).hexdigest()
        blurred_hash = hashlib.md5(blurred_path.read_bytes()).hexdigest()
        assert depth_hash != blurred_hash, "Depth and Blurred PNGs are identical"

        loaded = bpy.data.images.load(str(depth_path))
        pixels = np.empty(len(loaded.pixels), dtype=np.float32)
        loaded.pixels.foreach_get(pixels)
        pixels = pixels.reshape(loaded.size[1], loaded.size[0], 4)
        r_max = float(pixels[:, :, 0].max())
        r_mean = float(pixels[:, :, 0].mean())
        report["depth_png"] = {"r_max": r_max, "r_mean": r_mean}
        assert r_max > 0.5, f"Saved Depth PNG is empty (R max {r_max})"
        assert r_mean > 0.01, f"Saved Depth PNG mean is ~0 ({r_mean})"

        in_memory = bpy.data.images["DraftTestRelief_Depth"]
        buffer = np.empty(len(in_memory.pixels), dtype=np.float32)
        in_memory.pixels.foreach_get(buffer)
        assert float(buffer.max()) > 0.5, "In-memory depth image buffer is empty"

        # --- draft angle: walls excluded ------------------------------------
        # A 25 deg threshold puts the sphere's rim flanks (draft roughly
        # 10-30 deg at this relief height) into the LOW/NEAR bands while the
        # dome top stays OK; a production 3 deg threshold would grade the
        # whole gentle test surface OK and exercise nothing.
        settings.draft_pull_axis = "STORED"
        settings.draft_threshold = 25.0
        settings.draft_near_margin = 10.0
        settings.draft_exclude_side_walls = True
        relief.select_set(True)
        bpy.context.view_layer.objects.active = relief
        status = bpy.ops.object.orthorelief_draft_angle_apply()
        assert status == {"FINISHED"}, status

        categories = face_categories(relief)
        counts = {name: categories.count(name) for name in CATEGORY_COLORS}
        report["draft_excluding_walls"] = counts
        assert counts["OK"] > 0, "No face graded OK"
        assert counts["LOW"] + counts["NEAR"] > 0, "No slope graded LOW/NEAR"
        assert counts["EXCLUDED"] > 0, "Side walls/back were not excluded"
        assert counts["UNDERCUT"] == 0, (
            "A +Z height-field surface must not contain undercut faces"
        )
        assert relief["draft_angle_faces_ok"] == counts["OK"]
        assert "DraftAngle" in [slot.name for slot in relief.data.materials if slot]

        # Flat faces must grade better than steep surface faces.
        depsgraph = bpy.context.evaluated_depsgraph_get()
        evaluated_mesh = relief.evaluated_get(depsgraph).to_mesh()
        try:
            flat_ok = flat_total = steep_ok = steep_total = 0
            for polygon, category in zip(evaluated_mesh.polygons, categories):
                if category == "EXCLUDED":
                    continue
                if polygon.normal.z > 0.9:
                    flat_total += 1
                    flat_ok += category == "OK"
                elif polygon.normal.z < 0.3:
                    steep_total += 1
                    steep_ok += category == "OK"
        finally:
            relief.evaluated_get(depsgraph).to_mesh_clear()
        assert flat_total > 0 and steep_total > 0
        report["flat_ok_ratio"] = flat_ok / flat_total
        report["steep_ok_ratio"] = steep_ok / steep_total
        assert flat_ok / flat_total > steep_ok / steep_total, (
            "Flat faces should grade OK more often than steep faces"
        )

        # --- draft angle: walls included -> they grade as low draft ---------
        settings.draft_exclude_side_walls = False
        status = bpy.ops.object.orthorelief_draft_angle_apply()
        assert status == {"FINISHED"}, status
        categories_with_walls = face_categories(relief)
        counts_with_walls = {
            name: categories_with_walls.count(name) for name in CATEGORY_COLORS
        }
        report["draft_including_walls"] = counts_with_walls
        assert counts_with_walls["EXCLUDED"] == 0
        assert counts_with_walls["LOW"] > counts["LOW"], (
            "Silhouette side walls (0 deg draft) must add LOW faces"
        )

        # --- core API with an explicit pull direction ------------------------
        result = core.apply_draft_angle_colors(
            target_object=relief.name,
            pull_direction=(0.0, 0.0, 1.0),
            threshold_degrees=25.0,
            near_margin_degrees=10.0,
            exclude_side_walls=True,
        )
        assert result["counts"]["OK"] == counts["OK"]
        assert result["used_evaluated_mesh"] is True

        # --- clear ------------------------------------------------------------
        status = bpy.ops.object.orthorelief_draft_angle_clear()
        assert status == {"FINISHED"}, status
        assert relief.data.color_attributes.get(core.DRAFT_COLOR_ATTRIBUTE) is None
        assert "DraftAngle" not in [
            slot.name for slot in relief.data.materials if slot
        ]
        assert "draft_angle_threshold" not in relief.keys()

        with open(ARTIFACTS / "draft_test_report.json", "w", encoding="utf-8") as fh:
            json.dump(report, fh, ensure_ascii=False, indent=2)
        bpy.ops.wm.save_as_mainfile(
            filepath=str(ARTIFACTS / "draft_test_scene.blend")
        )
        print("DRAFT_ANGLE_OK", json.dumps(report, ensure_ascii=False))
    finally:
        orthographic_relief.unregister()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as temporary:
        ARTIFACTS = pathlib.Path(os.environ.get("RELIEF_TEST_ARTIFACTS", temporary))
        ARTIFACTS.mkdir(parents=True, exist_ok=True)
        main()
