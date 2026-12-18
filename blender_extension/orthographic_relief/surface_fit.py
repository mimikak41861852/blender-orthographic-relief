"""Opt-in local surface reconstruction and a linear 16-bit height map writer."""
import os
import struct
import tempfile
import zlib

import numpy as np


def fit_surface(z, mask, center_u=.5, center_v=.5, radius_u=.32, radius_v=.32,
                strength=1.0, max_change=.05):
    """Fit a degree-six height patch; its blend falls to zero at the selected ellipse.

    Positions/radii are fractions of the complete padded height map. The fit keeps
    the projection coordinates and does not modify any pixel outside this patch.
    """
    if strength <= 0 or max_change <= 0:
        return z.copy()
    h, w = z.shape
    u = (np.linspace(0, 1, w) - center_u) / max(radius_u, .01)
    v = (np.linspace(0, 1, h) - center_v) / max(radius_v, .01)
    r2 = v[:, None]**2 + u[None, :]**2
    inside = r2 < 1
    if (center_u-radius_u < 0 or center_u+radius_u > 1
            or center_v-radius_v < 0 or center_v+radius_v > 1
            or np.any(inside & ~mask.astype(bool))):
        raise ValueError("Curve Fit ellipse must be fully inside the projected silhouette; reduce or move it")
    iy, ix = np.nonzero(inside)
    powers = [(a, s-a) for s in range(7) for a in range(s+1)]
    # Bounded stratified sample; use a regular 2-D stride, not just every nth row.
    stride = max(1, int(np.ceil(np.sqrt(len(ix) / 14000))))
    keep = (ix % stride == 0) & (iy % stride == 0)
    uy, ux = v[iy[keep]], u[ix[keep]]
    heights = z[iy[keep], ix[keep]].astype(np.float64)
    if len(heights) < len(powers) * 3:
        raise ValueError("Curve Fit region has too few samples; increase preview or image resolution")
    design = np.column_stack([ux**a * uy**b for a, b in powers])
    coeff, _, rank, _ = np.linalg.lstsq(design, heights, rcond=None)
    if rank != len(powers):
        raise ValueError("Curve Fit region has too few distinct rows or columns")
    for _ in range(3):
        residual = heights - design @ coeff
        scale = 1.4826 * np.median(np.abs(residual - np.median(residual)))
        if scale < 1e-7:
            break
        weight = np.sqrt(np.minimum(1, 2.5 * scale / np.maximum(abs(residual), 1e-12)))
        coeff = np.linalg.lstsq(design * weight[:, None], heights * weight, rcond=None)[0]
    fitted = np.zeros(len(ix))
    for coefficient, (a, b) in zip(coeff, powers):
        fitted += coefficient * u[ix]**a * v[iy]**b
    original = z[iy, ix]
    # Fade position and tangent to the untouched surface in the outer 20%.
    mix = np.clip((1 - np.sqrt(r2[iy, ix])) / .20, 0, 1)
    mix = (mix * mix * (3 - 2 * mix)) * strength
    delta = np.clip(fitted - original, -max_change, max_change)
    result = z.copy()
    result[iy, ix] = np.clip(original + mix * delta, 0, 1)
    return result


def write_linear_png16(path, values):
    """Write grayscale uint16, bottom-up input, with no gamma transformation."""
    height, width = values.shape
    pixels = np.rint(np.clip(values[::-1], 0, 1) * 65535).astype(">u2")
    data = b"".join(b"\x00" + row.tobytes() for row in pixels)
    def chunk(kind, data):
        return (struct.pack(">I", len(data)) + kind + data
                + struct.pack(">I", zlib.crc32(kind + data)))
    fd, temporary = tempfile.mkstemp(prefix=".height_", dir=os.path.dirname(path) or ".")
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(b"\x89PNG\r\n\x1a\n")
            stream.write(chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 16, 0, 0, 0, 0)))
            stream.write(chunk(b"IDAT", zlib.compress(data, 6)))
            stream.write(chunk(b"IEND", b""))
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
