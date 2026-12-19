# Orthographic Relief

## 1.6.4 preview

In **Relief Geometry**, choose **Source Silhouette → Smooth Silhouette → Spline Outline** to fit closed contours. **Outline Offset (mm)** expands the fitted perimeter per side and shrinks holes. **Base Draft Angle** then widens the back below the relief. Both stages default to off. They disable Corrective Smooth when active. See [settings and limitations (日本語)](BASE_DRAFT_JA.md).

Orthographic Relief is a manual Blender extension that converts the active mesh
into a solid relief with no undercuts along a selected projection direction.

The extension performs four explicit steps when the user presses **Generate Relief**:

1. Capture the front-most surface as an orthographic depth image.
2. Convert depth to normalized height and apply Gaussian blur.
3. Rebuild the image as a single-valued height field on a closed base.
4. Add a Corrective Smooth modifier restricted to the relief surface.

**Base Shape** defaults to **Source Silhouette**. This trims the front, back,
and side wall to the projected outline of the source mesh, so an apple produces
an apple-shaped relief instead of an apple on a rectangular plaque. Choose
**Rectangle** to retain the original plaque output.

The longest-axis depth resolution can be set as high as 1024. Aspect fitting is
enabled by default so non-square sources retain full detail without generating a
needlessly square mesh. A silhouette solid needs front and back vertices, so a
fully occupied square image at resolution 1024 can approach 2.1 million vertices.
Resolution 512 is the recommended default.

## Use

1. Select a mesh object.
2. Open the 3D View sidebar with `N`.
3. Choose the **Relief** tab.
4. Set the projection and dimensions, then press **Generate Relief**.

`View From +Z` means looking from positive Z toward negative Z. `Camera` uses
the active scene camera orientation.

The undercut-free guarantee applies only along the selected projection direction.

## Live 3D preview

Press **Start Live Preview** to create a lightweight 3D relief, 128 samples by
default. Margin, Gaussian Blur, Depth Gamma, Minimum Height, and geometry settings
refresh automatically after a 0.2 second debounce. The source object is restored
when preview stops or the final relief is generated. Blur radius is scaled to
approximate the final resolution's world-space appearance.

## Draft angle visualization

The **Draft Angle (Mold Release)** box grades the active mesh for molding.
Press **Apply Colors** to compute each face's draft angle relative to the pull
direction and write it into a corner color attribute named `DraftAngle`, shown
through a dedicated emission material: green means the draft is sufficient,
yellow is borderline, red is below the minimum, and magenta is a negative
(undercut) draft. The pull direction defaults to the direction stored when the
relief was generated (+Z unless another projection was used) and can be
overridden per axis. The minimum draft defaults to 3 degrees. Side walls and
the back can be excluded (shown gray), which is recommended for silhouette
reliefs because their walls are parallel to the pull direction by
construction. Normals are taken from the evaluated mesh, so the grading
matches the shape after Corrective Smooth. Press **Clear** to remove the
attribute and material.

## CAD / Rhino quad copy

Select a relief and press **Create Native CAD Quad Copy** to bake its evaluated
modifiers and rebuild a lower-density, all-quad duplicate. The original object is
not changed. The only backend is Blender's bundled QuadriFlow; the optional
ReQuad "Adaptive Detail" backend present in 1.4.0 was removed in 1.5.0 because
remeshing is done downstream in Rhinoceros.

**Preserve Sharp Edges** is enabled by default. Sharp transitions around the
relief, side wall, and back may become intentional unwelded boundary seams. These
are accepted as valid output so Rhino `ToSubD` can convert them to crease edges
with `MeshCreases=Yes`. Disable **Preserve Sharp Edges** when a completely closed
manifold is more important than explicit SubD creases.

For STEP conversion, export the quad copy as OBJ, then use Rhino `ToSubD`,
`ToNURBS`, and STEP export. Do not use STL for this path because STL triangulates
the quad mesh.

## Privacy and connectivity

This extension has no MCP integration, network listener, telemetry, or background
service. Work starts only after the user starts Live Preview or presses a generate
button. File permission is declared solely because
the optional PNG export writes depth images to disk.

## License

GPL-3.0-or-later.
