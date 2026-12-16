"""Render a soft studio preview of the procedural kitten GLB.

This is a small CPU rasterizer so the asset can be checked without Blender or a
GPU. It reads the same scene description used by the exporter, so what is shown
here is the geometry in kitten.glb.

Run:
    python3 tools/render_kitten.py
"""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from kitten_model import Kitten, build, normalize


def _look_at(eye, target):
    forward = normalize(np.asarray(target, float) - np.asarray(eye, float))
    right = normalize(np.cross(forward, np.array([0.0, 1.0, 0.0])))
    up = normalize(np.cross(right, forward))
    return np.asarray(eye, float), right, up, forward


def _project(points, eye, right, up, forward, width, height, fov_deg):
    rel = points - eye
    xc = rel @ right
    yc = rel @ up
    zc = -(rel @ forward)
    f = 1.0 / math.tan(math.radians(fov_deg) * 0.5)
    z = np.maximum(-zc, 1e-5)
    sx = width * 0.5 + (xc * f / z) * (height * 0.5)
    sy = height * 0.5 - (yc * f / z) * (height * 0.5)
    return np.column_stack((sx, sy)), -zc


def _flatten(kitten: Kitten):
    vertices = []
    normals = []
    indices = []
    colors = []
    base = 0
    for part in kitten.parts:
        mesh = kitten.meshes[part.mesh]
        m = kitten.matrix(part)
        rot = m[:3, :3]
        # Correct normal transform for a rotation plus non-uniform scale.
        inv = np.linalg.inv(rot)
        v = mesh.vertices @ rot.T + np.asarray(part.translation)
        n = mesh.normals @ inv.T
        n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-9)
        vertices.append(v)
        normals.append(n)
        indices.append(mesh.indices + base)
        colors.append(np.tile(kitten.materials[mesh.material].color, (len(v), 1)))
        base += len(v)
    return (np.concatenate(vertices), np.concatenate(normals),
            np.concatenate(indices), np.concatenate(colors))


def render(kitten: Kitten, width: int = 860, height: int = 860,
           ss: int = 2, eye=(2.55, 2.20, 5.95),
           target=(0.0, 1.43, 0.0), fov: float = 33.0
           ) -> tuple[Image.Image, Image.Image]:
    W, H = width * ss, height * ss
    verts, norms, tris, colors = _flatten(kitten)
    eye, right, up, forward = _look_at(eye, target)
    points, depth = _project(verts, eye, right, up, forward, W, H, fov)

    rgb = np.zeros((H, W, 3), np.float32)
    alpha = np.zeros((H, W), np.float32)
    zbuf = np.full((H, W), np.inf, np.float32)

    key = normalize(np.array([-0.45, 0.90, 0.65]))
    fill = normalize(np.array([0.75, 0.35, 0.50]))
    rim = normalize(np.array([0.10, 0.20, -1.0]))
    ambient = 0.46

    for tri in tris:
        d = depth[tri]
        if np.any(d <= 0.05):
            continue
        xy = points[tri]
        if np.any(~np.isfinite(xy)):
            continue
        xmin = max(0, int(math.floor(xy[:, 0].min())))
        xmax = min(W - 1, int(math.ceil(xy[:, 0].max())))
        ymin = max(0, int(math.floor(xy[:, 1].min())))
        ymax = min(H - 1, int(math.ceil(xy[:, 1].max())))
        if xmin > xmax or ymin > ymax:
            continue

        x0, y0 = xy[0]
        x1, y1 = xy[1]
        x2, y2 = xy[2]
        denom = (y1 - y2) * (x0 - x2) + (x2 - x1) * (y0 - y2)
        if abs(denom) < 1e-9:
            continue
        ys, xs = np.mgrid[ymin:ymax + 1, xmin:xmax + 1]
        px = xs + 0.5
        py = ys + 0.5
        w0 = ((y1 - y2) * (px - x2) + (x2 - x1) * (py - y2)) / denom
        w1 = ((y2 - y0) * (px - x2) + (x0 - x2) * (py - y2)) / denom
        w2 = 1.0 - w0 - w1
        mask = (w0 >= -1e-5) & (w1 >= -1e-5) & (w2 >= -1e-5)
        if not np.any(mask):
            continue

        tri_depth = w0 * d[0] + w1 * d[1] + w2 * d[2]
        region = zbuf[ymin:ymax + 1, xmin:xmax + 1]
        mask &= tri_depth < region
        if not np.any(mask):
            continue

        n = (w0[..., None] * norms[tri[0]] +
             w1[..., None] * norms[tri[1]] +
             w2[..., None] * norms[tri[2]])
        n /= np.maximum(np.linalg.norm(n, axis=2, keepdims=True), 1e-9)
        view_dir = normalize(eye - (verts[tri[0]] + verts[tri[1]] + verts[tri[2]]) / 3.0)
        facing = n @ view_dir
        n[facing < 0] *= -1.0

        ndotl = np.clip(n @ key, 0.0, 1.0)
        ndotf = np.clip(n @ fill, 0.0, 1.0)
        rim_term = np.clip(1.0 - np.abs(n @ view_dir), 0.0, 1.0) ** 3
        base_color = colors[tri[0]]
        light = ambient + 0.72 * ndotl + 0.20 * ndotf
        shaded = base_color[None, None, :] * light[..., None]
        shaded += 0.10 * rim_term[..., None]
        # Very soft specular; strongest on eyes, gold and the glossy nose.
        spec = np.clip(n @ normalize(key + view_dir), 0.0, 1.0) ** 36
        roughness = 0.82
        spec_strength = 0.07
        if base_color[1] > 0.55 and base_color[2] > 0.35:
            spec_strength = 0.16
        shaded += spec[..., None] * spec_strength
        shaded = np.clip(shaded, 0.0, 1.0)

        target_rgb = rgb[ymin:ymax + 1, xmin:xmax + 1]
        target_a = alpha[ymin:ymax + 1, xmin:xmax + 1]
        target_rgb[mask] = shaded[mask]
        target_a[mask] = 1.0
        region[mask] = tri_depth[mask]

    # The image is float sRGB-ish; apply a gentle shoulder rather than clipping.
    out = np.clip(rgb, 0.0, 1.0)
    out = np.where(out <= 0.85, out, 0.85 + (out - 0.85) * 0.55)
    model = np.dstack((out, alpha))
    full = Image.fromarray((model * 255).astype(np.uint8), "RGBA")
    full = full.resize((width, height), Image.Resampling.LANCZOS)

    # --- studio backdrop and contact shadow --------------------------------
    top = np.array([255, 250, 242], dtype=float)
    bottom = np.array([247, 222, 205], dtype=float)
    ramp = np.linspace(0.0, 1.0, height)[:, None, None]
    bg = top[None, None, :] * (1.0 - ramp) + bottom[None, None, :] * ramp
    glow_y = np.linspace(-1.0, 1.0, height)[:, None]
    glow_x = np.linspace(-1.0, 1.0, width)[None, :]
    glow = np.exp(-((glow_x * 0.85) ** 2 + ((glow_y + 0.20) * 1.2) ** 2) * 1.8)
    bg = bg + glow[..., None] * np.array([8, 12, 15])
    bg = np.clip(bg, 0, 255).astype(np.uint8)
    canvas = Image.fromarray(bg, "RGB").convert("RGBA")

    shadow = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(shadow)
    # Project the floor point under the cat's centre.
    floor, _ = _project(np.array([[0.0, 0.02, 0.16]]), eye, right, up, forward,
                        width, height, fov)
    fx, fy = float(floor[0, 0]), float(floor[0, 1])
    sw, sh = width * 0.30, height * 0.055
    draw.ellipse((fx - sw, fy - sh, fx + sw, fy + sh), fill=(91, 57, 43, 62))
    shadow = shadow.filter(ImageFilter.GaussianBlur(radius=width * 0.025))
    canvas.alpha_composite(shadow)
    canvas.alpha_composite(full)
    return canvas.convert("RGB"), full


def main() -> int:
    root = Path(__file__).resolve().parents[1]
    out = root / "assets" / "kitten"
    out.mkdir(parents=True, exist_ok=True)
    kitten = build()
    preview, cutout = render(kitten)
    preview.save(out / "kitten-preview.png", optimize=True)
    cutout.save(out / "kitten-cutout.png", optimize=True)
    print(f"wrote {out / 'kitten-preview.png'}")
    print(f"wrote {out / 'kitten-cutout.png'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
