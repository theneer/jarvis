"""Build the stylized 3D kitten and export it as a self-contained GLB.

The reference is the peach kitten with teal eyes, a fish-collar and a yarn ball.
This is a hand-built, chibi-proportioned reconstruction, not a photogrammetry
scan. Geometry is generated from smooth primitives and shared between parts;
every part stays a named node so it can be rigged or animated later.

Run:
    python3 tools/kitten_model.py
"""

from __future__ import annotations

import json
import math
import struct
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import numpy as np


# ----------------------------------------------------------------------- math


def normalize(v: np.ndarray) -> np.ndarray:
    n = float(np.linalg.norm(v))
    return v / n if n > 1e-12 else np.array([0.0, 1.0, 0.0])


def q_axis(axis, angle: float) -> tuple[float, float, float, float]:
    axis = normalize(np.asarray(axis, dtype=float))
    s = math.sin(angle * 0.5)
    return (float(axis[0] * s), float(axis[1] * s),
            float(axis[2] * s), float(math.cos(angle * 0.5)))


def q_mul(a, b):
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    return (
        aw * bx + ax * bw + ay * bz - az * by,
        aw * by - ax * bz + ay * bw + az * bx,
        aw * bz + ax * by - ay * bx + az * bw,
        aw * bw - ax * bx - ay * by - az * bz,
    )


def q_euler(x: float, y: float, z: float):
    """Rotate around X, then Y, then Z (the order is only for art direction)."""
    return q_mul(q_mul(q_axis((0, 0, 1), z), q_axis((0, 1, 0), y)),
                 q_axis((1, 0, 0), x))


def q_between(a: np.ndarray, b: np.ndarray):
    """Shortest rotation carrying direction a onto direction b."""
    a = normalize(np.asarray(a, dtype=float))
    b = normalize(np.asarray(b, dtype=float))
    d = float(np.dot(a, b))
    if d > 0.999999:
        return (0.0, 0.0, 0.0, 1.0)
    if d < -0.999999:
        axis = np.cross(a, np.array([1.0, 0.0, 0.0]))
        if np.linalg.norm(axis) < 1e-6:
            axis = np.cross(a, np.array([0.0, 0.0, 1.0]))
        return q_axis(axis, math.pi)
    axis = np.cross(a, b)
    s = math.sqrt((1.0 + d) * 2.0)
    return (float(axis[0] / s), float(axis[1] / s),
            float(axis[2] / s), float(s * 0.5))


def q_matrix(q) -> np.ndarray:
    x, y, z, w = q
    return np.array([
        [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
        [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
        [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
    ])


# ------------------------------------------------------------------ materials


@dataclass(frozen=True)
class Material:
    name: str
    rgb: tuple[int, int, int]
    roughness: float = 0.82
    metallic: float = 0.0

    @property
    def color(self) -> np.ndarray:
        return np.array(self.rgb, dtype=float) / 255.0

    def gltf(self) -> dict:
        def linear(channel: int) -> float:
            c = channel / 255.0
            return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

        return {
            "name": self.name,
            "doubleSided": True,
            "pbrMetallicRoughness": {
                "baseColorFactor": [linear(c) for c in self.rgb] + [1.0],
                "metallicFactor": self.metallic,
                "roughnessFactor": self.roughness,
            },
        }


PEACH = Material("PeachFur", (243, 190, 151), 0.9)
PEACH_LIGHT = Material("PeachHighlight", (250, 207, 174), 0.92)
CREAM = Material("CreamFur", (255, 236, 214), 0.92)
PINK = Material("BlushPink", (235, 151, 154), 0.8)
NOSE_PINK = Material("NosePink", (222, 124, 134), 0.55)
TEAL = Material("TealIris", (48, 158, 156), 0.2)
TEAL_DARK = Material("DeepTeal", (22, 96, 99), 0.25)
DARK = Material("Charcoal", (54, 40, 41), 0.35)
WHITE = Material("EyeWhite", (255, 250, 240), 0.3)
HIGHLIGHT = Material("EyeHighlight", (255, 255, 252), 0.08)
GOLD = Material("CollarGold", (214, 166, 74), 0.3, 0.7)
YARN_PINK = Material("YarnPink", (242, 164, 180), 0.88)
YARN_MINT = Material("YarnMint", (159, 209, 190), 0.88)
YARN_YELLOW = Material("YarnButter", (246, 209, 132), 0.88)
YARN_BLUE = Material("YarnSky", (155, 190, 222), 0.88)


# ------------------------------------------------------------------- geometry


@dataclass
class Mesh:
    name: str
    material: str
    vertices: np.ndarray
    normals: np.ndarray
    indices: np.ndarray


@dataclass
class Part:
    name: str
    mesh: str
    translation: tuple[float, float, float] = (0.0, 0.0, 0.0)
    rotation: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 1.0)
    scale: tuple[float, float, float] = (1.0, 1.0, 1.0)
    role: str = "body"


def _sphere_arrays(segments: int = 28, rings: int = 18):
    verts, norms, indices = [], [], []
    for iy in range(rings + 1):
        theta = -math.pi / 2 + math.pi * iy / rings
        y = math.sin(theta)
        r = math.cos(theta)
        for ix in range(segments + 1):
            phi = 2 * math.pi * ix / segments
            x = r * math.cos(phi)
            z = r * math.sin(phi)
            verts.append((x, y, z))
            norms.append((x, y, z))
    stride = segments + 1
    for iy in range(rings):
        for ix in range(segments):
            a = iy * stride + ix
            b = a + 1
            c = a + stride
            d = c + 1
            indices.extend(((a, c, b), (b, c, d)))
    return np.asarray(verts, np.float32), np.asarray(norms, np.float32), np.asarray(indices, np.uint32)


def _torus_arrays(segments: int = 36, tube_segments: int = 12, tube: float = 0.12):
    verts, norms, indices = [], [], []
    for i in range(segments + 1):
        u = 2 * math.pi * i / segments
        cu, su = math.cos(u), math.sin(u)
        for j in range(tube_segments + 1):
            v = 2 * math.pi * j / tube_segments
            cv, sv = math.cos(v), math.sin(v)
            verts.append(((1 + tube * cv) * cu, (1 + tube * cv) * su, tube * sv))
            norms.append((cv * cu, cv * su, sv))
    stride = tube_segments + 1
    for i in range(segments):
        for j in range(tube_segments):
            a = i * stride + j
            b = a + 1
            c = a + stride
            d = c + 1
            indices.extend(((a, c, b), (b, c, d)))
    return np.asarray(verts, np.float32), np.asarray(norms, np.float32), np.asarray(indices, np.uint32)


def _cone_arrays(segments: int = 28):
    verts, norms, indices = [], [], []
    # Side ring. The normal of a unit-radius, unit-height cone is (x, 1, z).
    for i in range(segments):
        u = 2 * math.pi * i / segments
        x, z = math.cos(u), math.sin(u)
        verts.append((x, 0.0, z))
        norms.append(normalize(np.array((x, 1.0, z))))
    apex = len(verts)
    verts.append((0.0, 1.0, 0.0))
    norms.append((0.0, 1.0, 0.0))
    for i in range(segments):
        j = (i + 1) % segments
        indices.append((i, apex, j))
    # Base cap, kept separate so its normal can point straight down.
    base_center = len(verts)
    verts.append((0.0, 0.0, 0.0))
    norms.append((0.0, -1.0, 0.0))
    base_start = len(verts)
    for i in range(segments):
        u = 2 * math.pi * i / segments
        verts.append((math.cos(u), 0.0, math.sin(u)))
        norms.append((0.0, -1.0, 0.0))
    for i in range(segments):
        j = (i + 1) % segments
        indices.append((base_center, base_start + i, base_start + j))
    return np.asarray(verts, np.float32), np.asarray(norms, np.float32), np.asarray(indices, np.uint32)


def _cylinder_arrays(segments: int = 16):
    verts, norms, indices = [], [], []
    for i in range(segments):
        u = 2 * math.pi * i / segments
        x, z = math.cos(u), math.sin(u)
        verts.extend(((x, 0.0, z), (x, 1.0, z)))
        norms.extend(((x, 0.0, z), (x, 0.0, z)))
    for i in range(segments):
        j = (i + 1) % segments
        a, b = i * 2, i * 2 + 1
        c, d = j * 2, j * 2 + 1
        indices.extend(((a, c, b), (b, c, d)))
    for y, normal, reverse in ((0.0, (0.0, -1.0, 0.0), True),
                               (1.0, (0.0, 1.0, 0.0), False)):
        center = len(verts)
        verts.append((0.0, y, 0.0))
        norms.append(normal)
        start = len(verts)
        for i in range(segments):
            u = 2 * math.pi * i / segments
            verts.append((math.cos(u), y, math.sin(u)))
            norms.append(normal)
        for i in range(segments):
            j = (i + 1) % segments
            tri = (center, start + i, start + j)
            indices.append(tri[::-1] if reverse else tri)
    return np.asarray(verts, np.float32), np.asarray(norms, np.float32), np.asarray(indices, np.uint32)


def _smooth_curve(points, radii, steps: int = 5):
    """Catmull-Rom resampling so a tail bends instead of showing polygon kinks."""
    p = np.asarray(points, dtype=float)
    r = np.asarray(radii, dtype=float)
    padded = np.vstack((p[0], p, p[-1]))
    out = []
    out_r = []
    for i in range(len(p) - 1):
        p0, p1, p2, p3 = padded[i], padded[i + 1], padded[i + 2], padded[i + 3]
        for t in np.linspace(0.0, 1.0, steps, endpoint=False):
            t2, t3 = t * t, t * t * t
            out.append(0.5 * ((2 * p1) + (-p0 + p2) * t +
                              (2 * p0 - 5 * p1 + 4 * p2 - p3) * t2 +
                              (-p0 + 3 * p1 - 3 * p2 + p3) * t3))
            out_r.append(float(r[i] * (1 - t) + r[i + 1] * t))
    out.append(p[-1])
    out_r.append(float(r[-1]))
    return np.asarray(out), np.asarray(out_r)


def _tube_arrays(points, radii, segments: int = 16):
    pts, radii = _smooth_curve(points, radii)
    radii = np.asarray(radii, dtype=float)
    tangents = np.zeros_like(pts)
    tangents[1:-1] = pts[2:] - pts[:-2]
    tangents[0] = pts[1] - pts[0]
    tangents[-1] = pts[-1] - pts[-2]
    tangents = np.array([normalize(t) for t in tangents])
    verts, norms, indices = [], [], []
    for i, (point, radius, tangent) in enumerate(zip(pts, radii, tangents)):
        up = np.array([0.0, 1.0, 0.0])
        if abs(float(np.dot(up, tangent))) > 0.92:
            up = np.array([0.0, 0.0, 1.0])
        side = normalize(np.cross(tangent, up))
        normal2 = normalize(np.cross(side, tangent))
        for j in range(segments):
            u = 2 * math.pi * j / segments
            radial = math.cos(u) * side + math.sin(u) * normal2
            verts.append(tuple(point + radial * radius))
            norms.append(tuple(radial))
    for i in range(len(pts) - 1):
        for j in range(segments):
            k = (j + 1) % segments
            a = i * segments + j
            b = i * segments + k
            c = (i + 1) * segments + j
            d = (i + 1) * segments + k
            indices.extend(((a, c, b), (b, c, d)))
    return np.asarray(verts, np.float32), np.asarray(norms, np.float32), np.asarray(indices, np.uint32)


# --------------------------------------------------------------------- builder


class Kitten:
    def __init__(self):
        self.materials: dict[str, Material] = {}
        self.meshes: dict[str, Mesh] = {}
        self._mesh_cache: dict[tuple, str] = {}
        self.parts: list[Part] = []

    # -- materials and shared meshes ------------------------------------
    def _material(self, material: Material) -> str:
        self.materials.setdefault(material.name, material)
        return material.name

    def _shared(self, key, material: Material, factory: Callable) -> str:
        cache_key = (key, material.name)
        if cache_key in self._mesh_cache:
            return self._mesh_cache[cache_key]
        name = f"{key}_{material.name}"
        v, n, i = factory()
        self.meshes[name] = Mesh(name, self._material(material), v, n, i)
        self._mesh_cache[cache_key] = name
        return name

    def sphere(self, material: Material) -> str:
        return self._shared("Sphere", material, _sphere_arrays)

    def torus(self, material: Material, tube: float) -> str:
        return self._shared(f"Torus_{tube:g}", material,
                            lambda: _torus_arrays(tube=tube))

    def cone(self, material: Material) -> str:
        return self._shared("Cone", material, _cone_arrays)

    def cylinder(self, material: Material) -> str:
        return self._shared("Cylinder", material, _cylinder_arrays)

    def tail(self, material: Material) -> str:
        points = [(-0.54, 0.36, -0.47), (-0.84, 0.24, -0.58),
                  (-1.15, 0.31, -0.52), (-1.35, 0.57, -0.38),
                  (-1.40, 0.86, -0.24), (-1.30, 1.08, -0.13)]
        radii = [0.22, 0.20, 0.17, 0.14, 0.11, 0.075]
        name = f"TailCurve_{material.name}"
        if name not in self.meshes:
            v, n, i = _tube_arrays(points, radii)
            self.meshes[name] = Mesh(name, self._material(material), v, n, i)
        return name

    # -- scene ----------------------------------------------------------
    def ellipsoid(self, name, material, translation, scale, rotation=(0, 0, 0, 1),
                  role="body"):
        self.parts.append(Part(name, self.sphere(material), translation,
                               rotation, scale, role))

    def add(self, name, mesh, translation=(0, 0, 0), scale=(1, 1, 1),
            rotation=(0, 0, 0, 1), role="body"):
        self.parts.append(Part(name, mesh, translation, rotation, scale, role))

    def limb(self, name, material, p1, p2, radius_x, radius_z, role="limb"):
        p1 = np.asarray(p1, float)
        p2 = np.asarray(p2, float)
        direction = p2 - p1
        length = float(np.linalg.norm(direction))
        mid = tuple((p1 + p2) * 0.5)
        self.ellipsoid(name, material, mid,
                       (radius_x, length * 0.52, radius_z),
                       q_between(np.array([0.0, 1.0, 0.0]), direction), role)

    def build(self):
        # Torso and chest.
        self.ellipsoid("Body", PEACH, (0, 0.85, 0), (0.73, 0.82, 0.59))
        self.ellipsoid("Chest", CREAM, (0, 0.97, 0.43), (0.43, 0.55, 0.18))

        # Head is deliberately oversized, matching the reference's chibi look.
        self.ellipsoid("Head", PEACH, (0, 1.92, 0.02), (0.94, 0.84, 0.78), role="head")
        self.ellipsoid("Muzzle_L", CREAM, (-0.20, 1.75, 0.70), (0.24, 0.20, 0.16), role="face")
        self.ellipsoid("Muzzle_R", CREAM, (0.20, 1.75, 0.70), (0.24, 0.20, 0.16), role="face")
        self.ellipsoid("Chin", CREAM, (0.0, 1.64, 0.70), (0.15, 0.10, 0.11), role="face")

        # Nose, open smile and tongue.
        self.ellipsoid("Nose", NOSE_PINK, (0.0, 1.845, 0.835), (0.078, 0.056, 0.045), role="face")
        self.ellipsoid("Mouth", DARK, (0.0, 1.700, 0.875), (0.150, 0.083, 0.028), role="face")
        self.ellipsoid("Tongue", PINK, (0.0, 1.657, 0.892), (0.078, 0.032, 0.018), role="face")
        for side, label in ((-1, "L"), (1, "R")):
            self.add(f"Fang_{label}", self.cone(WHITE),
                     (side * 0.048, 1.765, 0.898), (0.018, 0.036, 0.012),
                     q_axis((0, 0, 1), math.pi), "face")
        self.add("Philtrum", self.cylinder(NOSE_PINK),
                 (0.0, 1.785, 0.892), (0.006, 0.045, 0.006),
                 q_axis((1, 0, 0), math.pi), "face")

        # Eyes: a dark rim, cream sclera, teal iris, pupil and two catchlights.
        for side, label in ((-1, "L"), (1, "R")):
            x = side * 0.335
            self.ellipsoid(f"EyeRim_{label}", DARK, (x, 2.015, 0.690),
                           (0.255, 0.285, 0.105), role="face")
            self.ellipsoid(f"EyeWhite_{label}", WHITE, (x, 2.012, 0.728),
                           (0.236, 0.266, 0.108), role="face")
            self.ellipsoid(f"Iris_{label}", TEAL, (x, 1.995, 0.792),
                           (0.188, 0.226, 0.060), role="eye")
            self.ellipsoid(f"Pupil_{label}", DARK, (x, 1.985, 0.842),
                           (0.097, 0.154, 0.030), role="eye")
            self.ellipsoid(f"Catchlight_{label}_1", HIGHLIGHT,
                           (side * 0.386, 2.070, 0.866),
                           (0.054, 0.069, 0.018), role="eye")
            self.ellipsoid(f"Catchlight_{label}_2", HIGHLIGHT,
                           (side * 0.285, 1.925, 0.872),
                           (0.022, 0.030, 0.012), role="eye")

        # Ears and pink inner ears. Slight outward tilt keeps them lively.
        for side, label in ((-1, "L"), (1, "R")):
            tilt = q_axis((0, 0, 1), side * -0.27)
            self.add(f"Ear_{label}", self.cone(PEACH),
                     (side * 0.53, 2.38, -0.02), (0.32, 0.56, 0.23), tilt, "ear")
            self.add(f"EarInner_{label}", self.cone(PINK),
                     (side * 0.545, 2.415, 0.095), (0.195, 0.40, 0.080), tilt, "ear")

        # Collar sits below the head so the beads and fish charm stay visible.
        self.add("Collar", self.torus(GOLD, 0.075),
                 (0, 1.225, 0), (0.51, 0.51, 0.51),
                 q_axis((1, 0, 0), math.pi / 2), "collar")
        for i in range(9):
            a = -1.18 + i * (2.36 / 8)
            bead = CREAM if i % 2 == 0 else GOLD
            self.ellipsoid(f"CollarBead_{i}", bead,
                           (0.51 * math.sin(a), 1.225, 0.51 * math.cos(a)),
                           (0.040, 0.040, 0.040), role="collar")

        # Fish charm hanging at the front.
        self.ellipsoid("FishCharm", GOLD, (0.40, 1.115, 0.545),
                       (0.055, 0.070, 0.025), role="collar")
        self.add("FishTail", self.cone(GOLD),
                 (0.435, 1.065, 0.55), (0.065, 0.095, 0.028),
                 q_axis((0, 0, 1), -1.25), "collar")
        self.ellipsoid("FishEye", DARK, (0.424, 1.138, 0.57),
                       (0.009, 0.009, 0.007), role="collar")

        # Front arms reaching toward the yarn ball.
        self.limb("Arm_L", PEACH, (-0.51, 1.25, 0.20), (-0.255, 1.04, 0.58),
                  0.155, 0.150)
        self.limb("Arm_R", PEACH, (0.51, 1.25, 0.20), (0.255, 1.04, 0.58),
                  0.155, 0.150)
        self.ellipsoid("Paw_L", CREAM, (-0.245, 1.035, 0.625),
                       (0.175, 0.150, 0.185), role="paw")
        self.ellipsoid("Paw_R", CREAM, (0.245, 1.035, 0.625),
                       (0.175, 0.150, 0.185), role="paw")
        for side, label in ((-1, "L"), (1, "R")):
            for i, dx in enumerate((-0.060, 0.0, 0.060)):
                self.ellipsoid(f"Toe_{label}_{i}", CREAM,
                               (side * 0.245 + dx, 1.095, 0.765),
                               (0.045, 0.052, 0.035), role="paw")

        # Haunches and forward-facing back feet.
        self.ellipsoid("Haunch_L", PEACH, (-0.50, 0.47, 0.02),
                       (0.34, 0.37, 0.39), role="leg")
        self.ellipsoid("Haunch_R", PEACH, (0.50, 0.47, 0.02),
                       (0.34, 0.37, 0.39), role="leg")
        self.ellipsoid("Foot_L", CREAM, (-0.37, 0.155, 0.30),
                       (0.24, 0.13, 0.31), role="paw")
        self.ellipsoid("Foot_R", CREAM, (0.37, 0.155, 0.30),
                       (0.24, 0.13, 0.31), role="paw")

        # Thick curling tail, swept clear of the body silhouette.
        self.add("Tail", self.tail(PEACH), role="tail")
        self.ellipsoid("TailTip", PEACH, (-1.30, 1.095, -0.13),
                       (0.075, 0.075, 0.075), role="tail")

        # Pastel yarn ball: cream core wrapped in thick, playful strands.
        self.ellipsoid("YarnBall", CREAM, (0, 1.015, 0.675),
                       (0.285, 0.285, 0.285), role="prop")
        bands = [
            (YARN_PINK, q_euler(math.pi / 2, 0.0, 0.0), 0.17),
            (YARN_MINT, q_euler(0.55, 0.35, 0.35), 0.17),
            (YARN_YELLOW, q_euler(1.25, -0.55, 0.15), 0.17),
            (YARN_BLUE, q_euler(-0.55, 1.05, 0.55), 0.17),
            (YARN_PINK, q_euler(0.15, 1.35, -0.75), 0.17),
            (YARN_MINT, q_euler(0.72, 1.48, 0.20), 0.09),
            (YARN_YELLOW, q_euler(1.52, 0.18, 1.10), 0.09),
            (YARN_BLUE, q_euler(-1.25, -0.35, 0.55), 0.09),
        ]
        for i, (mat, rot, tube) in enumerate(bands):
            self.add(f"YarnStrand_{i}", self.torus(mat, tube),
                     (0, 1.015, 0.675), (0.298, 0.298, 0.298), rot, "prop")

        # Six whiskers.
        for side, label in ((-1, "L"), (1, "R")):
            for i, dy in enumerate((-0.075, 0.0, 0.075)):
                p1 = (side * 0.255, 1.775 + dy * 0.35, 0.775)
                p2 = (side * (0.60 + i * 0.035), 1.775 + dy, 0.715)
                d = normalize(np.asarray(p2) - np.asarray(p1))
                self.add(f"Whisker_{label}_{i}", self.cylinder(CREAM),
                         p1, (0.0065, float(np.linalg.norm(np.asarray(p2) - np.asarray(p1))), 0.0065),
                         q_between(np.array([0.0, 1.0, 0.0]), d), "whisker")

        return self

    # -- transforms and bounds -----------------------------------------
    @staticmethod
    def matrix(part: Part) -> np.ndarray:
        m = np.eye(4)
        m[:3, :3] = q_matrix(part.rotation) @ np.diag(part.scale)
        m[:3, 3] = part.translation
        return m

    def world_vertices(self, part: Part) -> np.ndarray:
        mesh = self.meshes[part.mesh]
        return mesh.vertices @ self.matrix(part)[:3, :3].T + np.asarray(part.translation)

    def bounds(self):
        lo = np.full(3, np.inf)
        hi = np.full(3, -np.inf)
        for part in self.parts:
            v = self.world_vertices(part)
            lo = np.minimum(lo, v.min(axis=0))
            hi = np.maximum(hi, v.max(axis=0))
        return lo, hi

    def stats(self):
        lo, hi = self.bounds()
        triangles = sum(len(self.meshes[p.mesh].indices) for p in self.parts)
        vertices = sum(len(self.meshes[p.mesh].vertices) for p in self.parts)
        return {
            "nodes": len(self.parts),
            "meshes": len(self.meshes),
            "triangles": triangles,
            "vertices_instanced": vertices,
            "bounds_min": [round(float(x), 4) for x in lo],
            "bounds_max": [round(float(x), 4) for x in hi],
            "height": round(float(hi[1] - lo[1]), 4),
        }


# ------------------------------------------------------------------ GLB writer


class _Bin:
    def __init__(self):
        self.data = bytearray()
        self.views: list[dict] = []
        self.accessors: list[dict] = []

    def _align(self):
        while len(self.data) % 4:
            self.data.append(0)

    def accessor(self, array: np.ndarray, component: int, kind: str,
                 target: int, minmax: bool = False) -> int:
        array = np.ascontiguousarray(array)
        self._align()
        offset = len(self.data)
        raw = array.tobytes()
        self.data.extend(raw)
        view = {
            "buffer": 0,
            "byteOffset": offset,
            "byteLength": len(raw),
            "target": target,
        }
        self.views.append(view)
        acc = {
            "bufferView": len(self.views) - 1,
            "componentType": component,
            "count": int(array.size if kind == "SCALAR" else len(array)),
            "type": kind,
        }
        if minmax:
            flat = array.reshape(-1, 3)
            acc["min"] = [float(x) for x in flat.min(axis=0)]
            acc["max"] = [float(x) for x in flat.max(axis=0)]
        self.accessors.append(acc)
        return len(self.accessors) - 1


def export_glb(kitten: Kitten, path: Path) -> None:
    bin = _Bin()
    meshes_json = []
    mesh_indices = {}
    for name, mesh in kitten.meshes.items():
        pos = bin.accessor(mesh.vertices.astype(np.float32), 5126, "VEC3", 34962, True)
        nor = bin.accessor(mesh.normals.astype(np.float32), 5126, "VEC3", 34962)
        idx = bin.accessor(mesh.indices.reshape(-1).astype(np.uint32), 5125, "SCALAR", 34963)
        mesh_indices[name] = len(meshes_json)
        meshes_json.append({
            "name": name,
            "primitives": [{
                "attributes": {"POSITION": pos, "NORMAL": nor},
                "indices": idx,
                "material": list(kitten.materials).index(mesh.material),
            }],
        })

    nodes = []
    for part in kitten.parts:
        node = {
            "name": part.name,
            "mesh": mesh_indices[part.mesh],
            "translation": [float(x) for x in part.translation],
            "rotation": [float(x) for x in part.rotation],
            "scale": [float(x) for x in part.scale],
            "extras": {"role": part.role},
        }
        nodes.append(node)
    root_children = list(range(len(nodes)))
    lo, hi = kitten.bounds()
    root = {
        "name": "Kitten",
        "children": root_children,
        "extras": {
            "reference": "Peach chibi kitten with teal eyes, fish collar and yarn ball",
            "generator": "jarvis/tools/kitten_model.py",
            "units": "arbitrary; y-up; faces +Z",
            "bounds": {
                "min": [round(float(x), 4) for x in lo],
                "max": [round(float(x), 4) for x in hi],
            },
        },
    }
    nodes.append(root)
    root_index = len(nodes) - 1

    doc = {
        "asset": {"version": "2.0", "generator": "Jarvis kitten builder"},
        "scene": 0,
        "scenes": [{"name": "Kitten", "nodes": [root_index]}],
        "nodes": nodes,
        "meshes": meshes_json,
        "materials": [m.gltf() for m in kitten.materials.values()],
        "bufferViews": bin.views,
        "accessors": bin.accessors,
        "buffers": [{"byteLength": len(bin.data)}],
    }
    json_bytes = json.dumps(doc, separators=(",", ":")).encode("utf-8")
    while len(json_bytes) % 4:
        json_bytes += b" "
    binary = bytes(bin.data)
    while len(binary) % 4:
        binary += b"\x00"
    total = 12 + 8 + len(json_bytes) + 8 + len(binary)
    with path.open("wb") as fh:
        fh.write(struct.pack("<III", 0x46546C67, 2, total))
        fh.write(struct.pack("<II", len(json_bytes), 0x4E4F534A))
        fh.write(json_bytes)
        fh.write(struct.pack("<II", len(binary), 0x004E4942))
        fh.write(binary)


def build() -> Kitten:
    return Kitten().build()


def main() -> int:
    root = Path(__file__).resolve().parents[1]
    out = root / "assets" / "kitten"
    out.mkdir(parents=True, exist_ok=True)
    kitten = build()
    glb = out / "kitten.glb"
    export_glb(kitten, glb)
    stats = kitten.stats()
    print(f"wrote {glb} ({glb.stat().st_size / 1024:.1f} KiB)")
    print(json.dumps(stats, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
