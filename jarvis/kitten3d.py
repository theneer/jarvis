"""Small software renderer for Jarvis's kitten GLB.

The desktop overlay is a GTK3 drawing area, not a 3D viewport. Installing a
GL stack or a browser runtime just to draw one desktop pet would be a large
dependency for a small window, so this module reads the handful of glTF
features the kitten uses and paints it with NumPy + Pillow.

It is deliberately not a general glTF loader:

* only GLB buffers, triangle primitives, node TRS/matrix transforms, and PBR
  base-colour factors are read;
* materials use a simple diffuse/ambient model rather than full PBR;
* frames are cached by yaw and size, so walking changes the cached 3D view
  instead of re-rasterising 58k triangles on every GTK tick.

The public entry point is :class:`KittenRenderer`; ``render(yaw, size)``
returns a tightly cropped RGBA image with the kitten standing at the bottom.
"""

from __future__ import annotations

import json
import math
import struct
import threading
from pathlib import Path
from typing import Dict, Optional, Tuple

import numpy as np
from PIL import Image, ImageDraw

KITTEN_PATH = Path(__file__).resolve().parents[1] / "assets" / "kitten" / "kitten.glb"

_COMPONENT_TYPES = {
    5120: np.int8,
    5121: np.uint8,
    5122: np.int16,
    5123: np.uint16,
    5125: np.uint32,
    5126: np.float32,
}
_TYPE_COMPONENTS = {
    "SCALAR": 1,
    "VEC2": 2,
    "VEC3": 3,
    "VEC4": 4,
    "MAT2": 4,
    "MAT3": 9,
    "MAT4": 16,
}


class GlbError(ValueError):
    """The asset is not a GLB this renderer can draw."""


def _read_glb(path: Path) -> Tuple[dict, bytes]:
    data = Path(path).read_bytes()
    if len(data) < 20:
        raise GlbError("file is too short to be a GLB")
    magic, version, length = struct.unpack_from("<4sII", data, 0)
    if magic != b"glTF" or version != 2:
        raise GlbError("expected a glTF 2.0 binary")
    if length > len(data):
        raise GlbError("GLB header length is larger than the file")

    doc: Optional[dict] = None
    blob = b""
    offset = 12
    while offset + 8 <= length:
        chunk_len, chunk_type = struct.unpack_from("<II", data, offset)
        start = offset + 8
        end = start + chunk_len
        if end > length:
            raise GlbError("truncated GLB chunk")
        chunk = data[start:end]
        if chunk_type == 0x4E4F534A:       # JSON
            doc = json.loads(chunk.decode("utf-8").rstrip("\x00 "))
        elif chunk_type == 0x004E4942:     # BIN
            blob = chunk
        offset = end
        offset += (-offset) % 4
    if doc is None:
        raise GlbError("GLB has no JSON chunk")
    return doc, blob


def _accessor(doc: dict, blob: bytes, index: int) -> np.ndarray:
    accessor = doc["accessors"][index]
    if "sparse" in accessor:
        raise GlbError("sparse accessors are not supported")
    if "bufferView" not in accessor:
        return np.zeros((int(accessor.get("count", 0)),), dtype=np.float64)

    view = doc["bufferViews"][int(accessor["bufferView"])]
    dtype = np.dtype(_COMPONENT_TYPES[int(accessor["componentType"])]).newbyteorder("<")
    ncomp = _TYPE_COMPONENTS[accessor["type"]]
    count = int(accessor["count"])
    stride = int(view.get("byteStride") or dtype.itemsize * ncomp)
    start = int(view.get("byteOffset", 0)) + int(accessor.get("byteOffset", 0))
    if start < 0 or start + stride * max(0, count - 1) + dtype.itemsize * ncomp > len(blob):
        raise GlbError(f"accessor {index} points outside the binary chunk")

    if stride == dtype.itemsize * ncomp:
        arr = np.frombuffer(blob, dtype=dtype, count=count * ncomp,
                            offset=start).reshape(count, ncomp)
    else:
        arr = np.ndarray((count, ncomp), dtype=dtype, buffer=blob,
                         offset=start, strides=(stride, dtype.itemsize)).copy()

    if accessor.get("normalized") and dtype.kind in "iu":
        info = np.iinfo(dtype)
        arr = arr.astype(np.float64)
        arr = np.maximum(arr / max(abs(info.min), info.max), -1.0)
    return np.asarray(arr, dtype=np.float64)


def _node_matrix(node: dict) -> np.ndarray:
    if "matrix" in node:
        return np.asarray(node["matrix"], dtype=np.float64).reshape(4, 4).T

    tx, ty, tz = node.get("translation", (0.0, 0.0, 0.0))
    sx, sy, sz = node.get("scale", (1.0, 1.0, 1.0))
    qx, qy, qz, qw = node.get("rotation", (0.0, 0.0, 0.0, 1.0))
    length = math.sqrt(qx * qx + qy * qy + qz * qz + qw * qw)
    if length < 1e-12:
        qx, qy, qz, qw, length = 0.0, 0.0, 0.0, 1.0, 1.0
    qx, qy, qz, qw = qx / length, qy / length, qz / length, qw / length

    rot = np.array([
        [1 - 2 * (qy * qy + qz * qz), 2 * (qx * qy - qz * qw), 2 * (qx * qz + qy * qw)],
        [2 * (qx * qy + qz * qw), 1 - 2 * (qx * qx + qz * qz), 2 * (qy * qz - qx * qw)],
        [2 * (qx * qz - qy * qw), 2 * (qy * qz + qx * qw), 1 - 2 * (qx * qx + qy * qy)],
    ], dtype=np.float64)
    matrix = np.eye(4, dtype=np.float64)
    matrix[:3, :3] = rot @ np.diag((sx, sy, sz))
    matrix[:3, 3] = (tx, ty, tz)
    return matrix


def _linear_to_srgb(value: np.ndarray) -> np.ndarray:
    value = np.clip(value, 0.0, 1.0)
    return np.where(value <= 0.0031308,
                    value * 12.92,
                    1.055 * np.power(value, 1.0 / 2.4) - 0.055)


def _material_colour(doc: dict, index: int) -> np.ndarray:
    materials = doc.get("materials", [])
    if index < 0 or index >= len(materials):
        return np.array((1.0, 1.0, 1.0), dtype=np.float64)
    pbr = materials[index].get("pbrMetallicRoughness", {})
    factor = pbr.get("baseColorFactor", (1.0, 1.0, 1.0, 1.0))
    colour = np.asarray(factor[:3], dtype=np.float64)
    # The asset has no textures today. If one is added, the factor is still a
    # better fallback than dropping the material back to white.
    if "baseColorTexture" in pbr:
        return np.clip(colour, 0.0, 1.0)
    return np.clip(_linear_to_srgb(colour), 0.0, 1.0)


def _normalise_rows(values: np.ndarray) -> np.ndarray:
    lengths = np.linalg.norm(values, axis=-1, keepdims=True)
    return np.divide(values, lengths, out=np.zeros_like(values), where=lengths > 1e-12)


def load_kitten(path: Path = KITTEN_PATH
                ) -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Return (triangles, face normals, sRGB face colours, part ids).

    ``triangles`` is ``(N, 3, 3)`` in display space: one unit tall, standing on
    y=0, centred on the body rather than on the asymmetrical tail. ``part ids``
    group triangles from the same GLB node so the renderer can layer parts
    before sorting triangles inside each one.
    """
    doc, blob = _read_glb(Path(path))
    nodes = doc.get("nodes", [])
    meshes = doc.get("meshes", [])
    scene = doc.get("scenes", [{}])[doc.get("scene", 0)]
    roots = scene.get("nodes", [])

    all_points: list[np.ndarray] = []
    all_normals: list[np.ndarray] = []
    all_colours: list[np.ndarray] = []
    all_parts: list[np.ndarray] = []
    part_id = 0

    def visit(node_index: int, parent: np.ndarray) -> None:
        nonlocal part_id
        if node_index < 0 or node_index >= len(nodes):
            return
        node = nodes[node_index]
        world = parent @ _node_matrix(node)
        mesh_index = node.get("mesh")
        if mesh_index is not None:
            mesh = meshes[int(mesh_index)]
            for primitive in mesh.get("primitives", []):
                if int(primitive.get("mode", 4)) != 4:
                    continue
                attrs = primitive.get("attributes", {})
                if "POSITION" not in attrs:
                    continue
                positions = _accessor(doc, blob, int(attrs["POSITION"]))
                if positions.shape[0] == 0:
                    continue
                if "indices" in primitive:
                    indices = _accessor(doc, blob, int(primitive["indices"])).reshape(-1)
                else:
                    indices = np.arange(positions.shape[0], dtype=np.int64)
                indices = indices[:len(indices) - (len(indices) % 3)].astype(np.int64)
                if not len(indices):
                    continue

                triangles = positions[indices].reshape(-1, 3, 3)
                linear = world[:3, :3]
                translation = world[:3, 3]
                triangles = triangles @ linear.T + translation

                if "NORMAL" in attrs:
                    vert_normals = _accessor(doc, blob, int(attrs["NORMAL"]))
                    if len(vert_normals) >= positions.shape[0]:
                        vertices_n = vert_normals[indices].reshape(-1, 3, 3)
                        normal_matrix = np.linalg.inv(linear).T
                        vertices_n = vertices_n @ normal_matrix.T
                        face_normals = _normalise_rows(vertices_n.mean(axis=1))
                    else:
                        face_normals = np.zeros((len(triangles), 3))
                else:
                    face_normals = np.zeros((len(triangles), 3))

                edge1 = triangles[:, 1] - triangles[:, 0]
                edge2 = triangles[:, 2] - triangles[:, 0]
                geometric = _normalise_rows(np.cross(edge1, edge2))
                empty = np.linalg.norm(face_normals, axis=1) < 1e-9
                face_normals[empty] = geometric[empty]

                colour = _material_colour(doc, int(primitive.get("material", -1)))
                all_points.append(triangles)
                all_normals.append(face_normals)
                all_colours.append(np.broadcast_to(colour, (len(triangles), 3)).copy())
                all_parts.append(np.full(len(triangles), part_id, dtype=np.int32))
                part_id += 1

        for child in node.get("children", []):
            visit(int(child), world)

    for root in roots:
        visit(int(root), np.eye(4, dtype=np.float64))

    if not all_points:
        raise GlbError("the GLB contains no triangle geometry")

    triangles = np.concatenate(all_points, axis=0)
    normals = np.concatenate(all_normals, axis=0)
    colours = np.concatenate(all_colours, axis=0)
    parts = np.concatenate(all_parts, axis=0)

    points = triangles.reshape(-1, 3)
    low = points.min(axis=0)
    high = points.max(axis=0)
    height = float(high[1] - low[1])
    if not math.isfinite(height) or height <= 1e-9:
        raise GlbError("the kitten has no usable height")
    # Keep the body on x=z=0 instead of centring the asymmetrical curling tail;
    # that keeps the face over the cursor and leaves the tail as a silhouette.
    triangles = (triangles - np.array((0.0, low[1], 0.0))) / height
    return triangles, _normalise_rows(normals), colours, parts


class KittenRenderer:
    """Rasterises the kitten from a handful of cached yaw angles."""

    def __init__(self, path: Path = KITTEN_PATH):
        self.path = Path(path)
        self.triangles, self.normals, self.colours, self.parts = load_kitten(self.path)
        self._part_indices = [np.flatnonzero(self.parts == part)
                              for part in range(int(self.parts.max()) + 1)]
        self._cache: Dict[Tuple[int, float], Image.Image] = {}
        self._cache_lock = threading.Lock()
        # A three-quarter view is a better desktop pet than a passport photo,
        # and the slight elevation shows the muzzle and yarn instead of flattening them.
        self._eye = np.array((0.0, 1.56, 3.35), dtype=np.float64)
        self._target = np.array((0.0, 0.53, 0.0), dtype=np.float64)
        forward = _normalise_rows((self._target - self._eye)[None, :])[0]
        right = _normalise_rows(np.cross(forward, np.array((0.0, 1.0, 0.0)))[None, :])[0]
        up = np.cross(right, forward)
        self._right, self._up, self._forward = right, up, forward
        self._light = _normalise_rows(np.array((-0.42, 0.86, 0.78))[None, :])[0]

    def yaw_for_direction(self, dx: float, dy: float) -> float:
        """Turn the kitten slightly toward horizontal travel, never fully sideways."""
        if abs(dx) < 0.01 and abs(dy) < 0.01:
            return 0.0
        return max(-0.72, min(0.72, dx * 1.15))

    def render(self, yaw: float = 0.0, size: int = 192) -> Image.Image:
        size = max(48, int(size))
        key = (size, round(float(yaw), 3))
        with self._cache_lock:
            cached = self._cache.get(key)
        if cached is not None:
            return cached

        # Draw at 2x and downsample: the whiskers and thin yarn strands are
        # sub-pixel at the desktop size, and without this they disappear.
        ss = 2
        width = height = size * ss
        cosa, sina = math.cos(yaw), math.sin(yaw)
        rotation = np.array(((cosa, 0.0, sina),
                             (0.0, 1.0, 0.0),
                             (-sina, 0.0, cosa)), dtype=np.float64)
        points = self.triangles @ rotation.T
        normals = self.normals @ rotation.T

        rel = points - self._eye
        vx = rel @ self._right
        vy = rel @ self._up
        depth = rel @ self._forward

        # 1.35 vertical units in the camera is a comfortable margin around the
        # one-unit kitten, including the ear tips.
        scale = min(width, height) * 0.92 / 1.35
        sx = width * 0.50 + vx * scale
        sy = height * 0.55 - vy * scale

        # Light both sides of double-sided materials: the tail and open ear
        # cones are thin and would otherwise become black triangles from behind.
        centroid = points.mean(axis=1)
        to_eye = _normalise_rows(self._eye - centroid)
        facing = np.where(np.sum(normals * to_eye, axis=1) < 0.0, -1.0, 1.0)
        normals = normals * facing[:, None]
        diffuse = np.clip(normals @ self._light, 0.0, 1.0)
        fill = np.clip(normals @ _normalise_rows(np.array((0.68, 0.25, 0.64))[None, :])[0],
                       0.0, 1.0)
        shade = 0.48 + 0.56 * diffuse + 0.10 * fill
        rgb = np.clip(self.colours * shade[:, None], 0.0, 1.0)
        rgba = np.concatenate((rgb * 255.0,
                               np.full((len(rgb), 1), 255.0)), axis=1).astype(np.uint8)

        image = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        draw = ImageDraw.Draw(image)
        # Layer whole parts before sorting triangles inside them. The face is
        # built from overlapping blobs (head, muzzle, eyes, nose); a global
        # triangle sort z-fights those layers into speckles. Part depth keeps
        # the muzzle in front of the head, then each part uses a local painter
        # sort for its own curved surface.
        tri_depth = depth.mean(axis=1)
        part_depth = np.array([
            float(tri_depth[idx].mean()) if len(idx) else float("inf")
            for idx in self._part_indices
        ])
        # np.lexsort's last key is primary. Sort far-to-near, and when two
        # parts share a centre depth (the ball and its strands do), preserve
        # the artist's node order so the strands are not hidden by the ball.
        part_ids = np.arange(len(self._part_indices))
        for part in np.lexsort((part_ids, -part_depth)):
            indices = self._part_indices[int(part)]
            indices = indices[np.argsort(tri_depth[indices])[::-1]]
            for i in indices:
                x0, y0 = sx[i, 0], sy[i, 0]
                x1, y1 = sx[i, 1], sy[i, 1]
                x2, y2 = sx[i, 2], sy[i, 2]
                if max(x0, x1, x2) < 0 or min(x0, x1, x2) >= width:
                    continue
                if max(y0, y1, y2) < 0 or min(y0, y1, y2) >= height:
                    continue
                colour = tuple(int(v) for v in rgba[i])
                draw.polygon(((x0, y0), (x1, y1), (x2, y2)),
                             fill=colour, outline=colour)

        image = image.resize((size, size), Image.Resampling.LANCZOS)
        bbox = image.getchannel("A").getbbox()
        if bbox:
            margin = max(2, int(size * 0.025))
            left, top, right, bottom = bbox
            left, top = max(0, left - margin), max(0, top - margin)
            right, bottom = min(size, right + margin), min(size, bottom + margin)
            image = image.crop((left, top, right, bottom))
        with self._cache_lock:
            self._cache[key] = image
            if len(self._cache) > 48:
                self._cache.pop(next(iter(self._cache)))
        return image
