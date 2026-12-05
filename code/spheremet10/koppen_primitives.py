"""Geometry and climate margin functions ported from the local CPS-Net spherical_pangu_denoiser.py."""
import math
import numpy as np
from scipy.spatial.transform import Rotation

def _unit_normalize(pts: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(pts, axis=-1, keepdims=True)
    return pts / np.maximum(norms, 1e-12)

def _subdivide_icosahedron(verts: np.ndarray, faces: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    v_list = verts.tolist()
    edge_cache: dict[tuple[int, int], int] = {}

    def midpoint(a: int, b: int) -> int:
        key = (a, b) if a < b else (b, a)
        if key not in edge_cache:
            mid = 0.5 * (verts[a] + verts[b])
            mid = mid / max(float(np.linalg.norm(mid)), 1e-12)
            edge_cache[key] = len(v_list)
            v_list.append(mid.tolist())
        return edge_cache[key]

    new_faces = []
    for a, b, c in faces:
        ab = midpoint(a, b)
        bc = midpoint(b, c)
        ca = midpoint(c, a)
        new_faces.extend([[a, ab, ca], [ab, b, bc], [ca, bc, c], [ab, bc, ca]])
    return np.asarray(v_list, dtype=np.float64), np.asarray(new_faces, dtype=np.int64)

def compute_receiver_local_edge_features(
    verts: np.ndarray, senders: np.ndarray, receivers: np.ndarray
) -> np.ndarray:
    """Transplanted GraphCast SO(3) receiver-local tangent-plane relative edge coords + chord/geodesic len."""
    src_xyz = verts[senders]
    dst_xyz = verts[receivers]
    diff = src_xyz - dst_xyz

    # Local right-handed orthonormal triad at receiver: radial outward, East, North.
    e_r = _unit_normalize(dst_xyz)
    east_raw = np.stack([-dst_xyz[:, 1], dst_xyz[:, 0], np.zeros_like(dst_xyz[:, 0])], axis=-1)
    east_norm = np.linalg.norm(east_raw, axis=-1, keepdims=True)
    # Safeguard only if custom non-pole-parallel mesh ever has an exact pole node.
    fallback = np.tile(np.array([[0.0, 1.0, 0.0]], dtype=np.float64), (len(dst_xyz), 1))
    e_east = np.where(east_norm > 1e-8, east_raw / np.maximum(east_norm, 1e-8), fallback)
    e_north = _unit_normalize(np.cross(e_r, e_east))

    d_radial = np.sum(diff * e_r, axis=-1, keepdims=True)
    d_east = np.sum(diff * e_east, axis=-1, keepdims=True)
    d_north = np.sum(diff * e_north, axis=-1, keepdims=True)
    chord = np.linalg.norm(diff, axis=-1, keepdims=True)
    geo = 2.0 * np.arcsin(np.clip(0.5 * chord, 0.0, 1.0))
    return np.concatenate([d_radial, d_east, d_north, chord, geo], axis=-1).astype(np.float32)

def build_icosahedral_multimesh(
    subdivisions: int = 4, pole_parallel_faces: bool = True
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """GraphCast `pole_parallel_faces=True` icosahedral multi-mesh (`2,562` nodes at level 4, no pole nodes)."""
    phi = (1.0 + math.sqrt(5.0)) / 2.0
    verts_list = []
    for c1 in (1.0, -1.0):
        for c2 in (phi, -phi):
            verts_list.append((c1, c2, 0.0))
            verts_list.append((0.0, c1, c2))
            verts_list.append((c2, 0.0, c1))
    verts = _unit_normalize(np.asarray(verts_list, dtype=np.float64))
    faces = np.asarray(
        [
            (0, 1, 2), (0, 6, 1), (8, 0, 2), (8, 4, 0), (3, 8, 2),
            (3, 2, 7), (7, 2, 1), (0, 4, 6), (4, 11, 6), (6, 11, 5),
            (1, 5, 7), (4, 10, 11), (4, 8, 10), (10, 8, 3), (10, 3, 9),
            (11, 10, 9), (11, 9, 5), (5, 9, 7), (9, 3, 7), (1, 6, 5),
        ],
        dtype=np.int64,
    )
    if pole_parallel_faces:
        # Exact GraphCast icosahedral_mesh.py:L215-219 rotation eliminating polar vertex singularity.
        angle_between_faces = 2.0 * np.arcsin(phi / math.sqrt(3.0))
        rotation_angle = (np.pi - angle_between_faces) / 2.0
        rot = Rotation.from_euler("y", rotation_angle).as_matrix()
        verts = _unit_normalize(verts @ rot)

    all_edges: set[tuple[int, int]] = set()

    def _collect(f_arr: np.ndarray) -> None:
        for a, b, c in f_arr.tolist():
            for u, v in ((a, b), (b, c), (c, a)):
                all_edges.add((u, v))
                all_edges.add((v, u))

    _collect(faces)
    for _ in range(subdivisions):
        verts, faces = _subdivide_icosahedron(verts, faces)
        _collect(faces)
    edges = np.asarray(sorted(all_edges), dtype=np.int64)
    edge_attr = compute_receiver_local_edge_features(verts, edges[:, 0], edges[:, 1])
    return verts.astype(np.float32), edges, edge_attr

def _compute_koppen_margins_9ch(t_phys: np.ndarray, p_phys: np.ndarray, f_land: np.ndarray) -> np.ndarray:
    """Compute 8 bounded Beck Köppen phase margins + 1 warm-arid validity indicator `(Y, 9, 90, 180)` in `[-1, 1]`."""
    t_ann = t_phys.mean(axis=1)
    p_ann = np.maximum(p_phys.sum(axis=1), 0.0)
    north = np.array([3, 4, 5, 6, 7, 8])
    south = np.array([0, 1, 2, 9, 10, 11])
    warm_north = t_phys[:, north].mean(axis=1) > t_phys[:, south].mean(axis=1)
    ps = np.where(warm_north, p_phys[:, north].sum(axis=1), p_phys[:, south].sum(axis=1))
    pw = np.where(warm_north, p_phys[:, south].sum(axis=1), p_phys[:, north].sum(axis=1))
    sd = np.where(warm_north, p_phys[:, north].min(axis=1), p_phys[:, south].min(axis=1))
    sw = np.where(warm_north, p_phys[:, north].max(axis=1), p_phys[:, south].max(axis=1))
    wd = np.where(warm_north, p_phys[:, south].min(axis=1), p_phys[:, north].min(axis=1))
    ww = np.where(warm_north, p_phys[:, south].max(axis=1), p_phys[:, north].max(axis=1))
    t_hot = t_phys.max(axis=1)
    t_cold = t_phys.min(axis=1)

    p_th = np.maximum(20.0 * t_ann + np.where(ps > 2.333 * pw, 280.0, np.where(pw > 2.333 * ps, 0.0, 140.0)), 0.0)
    m_trop = np.tanh((t_cold - 18.0) / 10.0)
    m_freez = np.tanh((t_cold - 0.0) / 10.0)
    m_pole = np.tanh((t_hot - 10.0) / 10.0)
    m_hotsum = np.tanh((t_hot - 22.0) / 10.0)
    m_arid_hk = np.tanh((t_ann - 18.0) / 10.0)
    warm_arid_valid = ((t_ann >= 0.0) & (f_land[None] > 0.0)).astype(np.float32)
    m_steppe = np.clip((p_ann - p_th) / (p_ann + p_th + 10.0), -1.0, 1.0) * warm_arid_valid
    m_desert = np.clip((p_ann - 0.5 * p_th) / (p_ann + 0.5 * p_th + 10.0), -1.0, 1.0) * warm_arid_valid
    m_seas = np.tanh(np.minimum((sd - np.minimum(40.0, ww / 3.0)) / 40.0, (wd - sw / 10.0) / (sw / 10.0 + 10.0)))

    land_mask = (f_land > 0.0).astype(np.float32)[None, None]
    margins_8 = np.stack([m_trop, m_freez, m_pole, m_hotsum, m_arid_hk, m_steppe, m_desert, m_seas], axis=1) * land_mask
    return np.concatenate([margins_8, warm_arid_valid[:, None]], axis=1).astype(np.float32)
