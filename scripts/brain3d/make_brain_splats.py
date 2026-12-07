"""Build the Second Look illustration from the public symmetric adult template.

From the repo root, with numpy, scipy, nibabel, nilearn and scikit-image installed:
    python scripts/brain3d/make_brain_splats.py

Use --count 2000 --output DIR for a small reproducibility check.
"""
import argparse
import gzip
import json
import struct
import sysconfig
from pathlib import Path

import nibabel as nib
import numpy as np
from scipy import ndimage
from scipy.spatial import cKDTree
from skimage.measure import marching_cubes

ROOT = Path(__file__).resolve().parents[2]
TEMPLATE = Path(sysconfig.get_path("purelib")) / "nilearn/datasets/data"
# The SVG has the forehead to the left and the cerebellum to the right.
# That is a left lateral view. The center and all lesion dimensions are invented.
CENTER = np.array([-45., -48., 37.])
RADII = np.array([10., 15., 12.])
ORIGIN = np.array([0., -20., 5.])


def axes(ras):
    """Rotate RAS into display axes: posterior right, superior up, left forward."""
    return ras[..., [1, 2, 0]] * [-1, 1, -1]


def world(ras):
    return axes(ras - ORIGIN) * .01


def unit(v):
    return v / np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), 1e-12)


def sample(volume, ijk):
    return ndimage.map_coordinates(volume, ijk.T, order=1, mode="nearest")


def load_map(kind):
    path = TEMPLATE / f"mni_icbm152_{kind}_tal_nlin_sym_09a_converted.nii.gz"
    image = nib.as_closest_canonical(nib.load(path))
    return image.get_fdata(dtype=np.float32) / 255, image.affine


def byte(value):
    return np.clip(np.rint(value), 0, 255).astype(np.uint8)


def write_spz(folder, name, ras, scale, rgb, alpha, normal=None):
    """Standard gzip SPZ v2, degree zero, in right/up/back scene coordinates."""
    count = len(ras)
    pos = np.rint(world(ras) * 4096).astype("<i4", order="C")
    # Signed little endian 24-bit fixed point; fields are stored in separate planes.
    pos = pos.view(np.uint8).reshape(count, 3, 4)[:, :, :3]
    scales = np.broadcast_to(np.asarray(scale) * .01, (count, 3))
    # SPZ stores the DC spherical harmonic coefficient scaled by 0.15.
    color = byte(127.5 + (rgb / 255 - .5) * (255 * .15 / .2820947918))
    rot = np.zeros((count, 3))
    if normal is not None:
        n = axes(normal)
        # A disc has two equivalent normals. Use the one facing local +Z so
        # the shortest rotation stays well conditioned at both poles.
        n = n * np.where(n[:, 2:] < 0, -1, 1)
        rot[:, :2] = n[:, [1, 0]] * [-1, 1] / np.sqrt(2 * (1 + n[:, 2:]))
    fields = [pos, byte(np.broadcast_to(alpha, (count,)) * 255), color,
              byte((np.log(scales) + 10) * 16), byte((rot + 1) * 127.5)]
    raw = struct.pack("<IIIBBBB", 0x5053474E, 2, count, 0, 12, 0, 0)
    path = folder / (name + ".spz")
    path.write_bytes(gzip.compress(raw + b"".join(f.tobytes() for f in fields),
                                   compresslevel=6, mtime=0))
    print(f"{name:10} {count:7,d} splats  {path.stat().st_size:9,d} bytes")


def cortex(rng, count, tissue, t1, affine, folder):
    density = ndimage.gaussian_filter(tissue, .72)
    vertices, faces, normals, _ = marching_cubes(density, .68, allow_degenerate=False)
    triangles = vertices[faces]
    edges = triangles[:, 1:] - triangles[:, :1]
    areas = np.linalg.norm(np.cross(edges[:, 0], edges[:, 1]), axis=1).astype(float)
    # Stratify the area distribution to avoid random clumps on the pale cortex.
    cumulative = np.cumsum(areas)
    samples = (np.arange(count) + rng.random(count)) * (cumulative[-1] / count)
    face = np.searchsorted(cumulative, samples)
    uv = rng.random((count, 2))
    uv = np.where(uv.sum(axis=1, keepdims=True) > 1, 1 - uv, uv)
    weights = np.column_stack([1 - uv.sum(axis=1), uv])
    ijk = (triangles[face] * weights[:, :, None]).sum(axis=1)
    n = unit((normals[faces[face]] * weights[:, :, None]).sum(axis=1))
    ras = nib.affines.apply_affine(affine, ijk)

    # Tissue surrounding an outward sample occludes light in the narrow folds.
    occupancy = ndimage.gaussian_filter((density > .68).astype(np.float32), 3.5)
    exposure = np.clip(1 - 1.65 * sample(occupancy, ijk + n * 2.4), 0, 1)
    key = np.maximum(0, n @ unit(np.array([-.52, .36, .77])))
    rim = np.maximum(0, n @ unit(np.array([.4, -.86, .48]))) ** 4
    light = np.clip(.08 + .58 * exposure + .32 * key + .13 * rim
                    + .12 * (sample(t1, ijk) - .55), 0, 1)
    rgb = np.array([66, 49, 62]) + light[:, None] * [187, 182, 151]
    radius = rng.uniform(1.10, 1.25, count) * np.sqrt(areas.sum() / (count * 2.8))
    scales = np.column_stack([radius, radius, radius * .18])

    x, y, z = ras.T
    # A feathered illustrative patch, not an atlas label.
    region = ((y + 46) / 31) ** 2 + ((z - 48) / 29) ** 2
    patch = (x < -13) & (rng.random(count) < np.clip((1.14 - region) / .32, 0, 1))
    for name, mask in [("left", (x < 0) & ~patch), ("right", x >= 0), ("parietal", patch)]:
        write_spz(folder, name, ras[mask], scales[mask], rgb[mask], .87, n[mask])
    return ras


def contour(u):
    return (1 + .095 * np.sin(4 * u[:, 1] + 2 * u[:, 2]) * np.cos(5 * u[:, 0])
            + .065 * np.sin(6 * u[:, 2] - 2 * u[:, 0]) + .037 * np.cos(9 * u[:, 1]))


def lesion(rng, counts, wm, affine, surface, folder):
    for name in ("ring", "core"):
        count = counts[name]
        u = unit(rng.normal(size=(count, 3)))
        r = contour(u) * (rng.normal(1, .045, count) if name == "ring"
                          else .82 * rng.random(count) ** (1 / 3))
        points = CENTER + u * RADII * r[:, None]
        # Thin enhancing walls show their brightest rim at grazing angles.
        edge = 1 - abs(u[:, 0])
        tone = np.clip(.19 + .55 * edge + .23 * u[:, 2] + rng.normal(0, .1, count), 0, 1)
        if name == "ring":
            color = np.array([163, 54, 19]) + tone[:, None] * [92, 158, 103]
            alpha = .068 + .55 * edge ** 1.6
            scales = [.57, .57, .30]
        else:
            color = np.array([38, 22, 32]) + tone[:, None] * [46, 26, 14]
            alpha, scales = .70, [.85, .85, .85]
        write_spz(folder, name, points, scales, color, alpha, unit(u / RADII))

    for name in ("swelling", "cells"):
        count = counts[name]
        u = unit(rng.normal(size=(count * 25, 3)))
        excess = rng.gamma(2.2, .21, len(u)) if name == "swelling" else rng.exponential(.42, len(u)) + .16
        r = contour(u) + np.minimum(excess, 1.75)
        candidates = CENTER + u * RADII * r[:, None]
        ijk = nib.affines.apply_affine(np.linalg.inv(affine), candidates)
        probability = sample(wm, ijk) ** (1.7 if name == "swelling" else .65)
        points = candidates[rng.choice(len(u), count, replace=False, p=probability / probability.sum())]
        t = rng.random((count, 1))
        if name == "swelling":
            rgb = np.array([82, 143, 167]) + t * [59, 68, 55]
            write_spz(folder, name, points, [1.36, 1.57, 1.15], rgb, .026)
        else:
            rgb = np.array([237, 152, 77]) + t * [18, 90, 106]
            write_spz(folder, name, points, [.32, .32, .32], rgb, .95)

    # Follow the local lateral surface in short, branching cortical arcs.
    start = CENTER + [-17, 16, 4]
    ends = np.array([[0, 9, 6], [0, 7, -5], [0, -5, 7], [0, -4, -6]])
    t = rng.random((counts["spark"], 1))
    points = start + ends[rng.integers(len(ends), size=len(t))] * t
    points[:, 2] += 1.25 * np.sin(6 * t[:, 0])
    lateral = surface[surface[:, 0] < -45]
    _, idx = cKDTree(lateral).query(points)
    points = lateral[idx] + rng.normal(0, .33, points.shape)
    write_spz(folder, "spark", points, [.43, .43, .43],
              np.array([251, 177, 100]) + rng.random((len(t), 1)) * [4, 77, 119], .8)
    return [CENTER + [-4, -2, 13], CENTER + [-2, 5, -17], points.mean(axis=0),
            CENTER + [1, 13, 20], CENTER + [0, -23, -3]]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=152)
    parser.add_argument("--count", type=int, default=204000)
    parser.add_argument("--output", type=Path, default=ROOT / "docs/second-look/3d")
    args = parser.parse_args()
    if args.count < 1000:
        parser.error("--count must be at least 1000")
    args.output.mkdir(parents=True, exist_ok=True)
    notice = ROOT.parent / "brain3d-staging/MNI_ICBM152_LICENSE.txt"
    if not notice.is_file():
        notice = ROOT / "docs/second-look/3d/NOTICE.txt"
    (args.output / "NOTICE.txt").write_bytes(notice.read_bytes())
    rng = np.random.default_rng(args.seed)
    wm, affine = load_map("wm")
    gm, _ = load_map("gm")
    t1, _ = load_map("t1")
    counts = {k: max(1, round(args.count * v / 204000)) for k, v in
              dict(ring=7600, core=3400, swelling=6100, cells=490, spark=410).items()}
    surface = cortex(rng, args.count - sum(counts.values()), gm + wm, t1, affine, args.output)
    anchors = lesion(rng, counts, wm, affine, surface, args.output)
    markers = {i: world(point).round(5).tolist() for i, point in enumerate(anchors, 1)}
    (args.output / "markers.json").write_text(json.dumps(markers, indent=2) + "\n")


if __name__ == "__main__":
    main()
