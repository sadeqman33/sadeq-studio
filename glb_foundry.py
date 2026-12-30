"""Pure-Python glTF 2.0 (.glb) PBR Foundry & Image-to-3D Relief Generator for Sadeq Studio."""
from __future__ import annotations

import io, json, math, struct
from pathlib import Path
from typing import Callable, Iterable
from PIL import Image, ImageFilter

GLB_MAGIC, GLB_VERSION, CHUNK_JSON, CHUNK_BIN, TAU = 0x46546C67, 2, 0x4E4F534A, 0x004E4942, math.tau

# --- Vector, Mesh & Material Helpers -------------------------------------------------------------
_vadd = lambda a, b: (a[0] + b[0], a[1] + b[1], a[2] + b[2])
_vsub = lambda a, b: (a[0] - b[0], a[1] - b[1], a[2] - b[2])
_vmul = lambda a, s: (a[0] * s, a[1] * s, a[2] * s)
_vdot = lambda a, b: a[0] * b[0] + a[1] * b[1] + a[2] * b[2]
_vcross = lambda a, b: (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])
_vnorm = lambda v, fb=(0.0, 1.0, 0.0): (v[0] / n, v[1] / n, v[2] / n) if (n := math.hypot(*v)) > 1e-12 else fb

def _rot_xyz(v, rot):
    x, y, z = v
    if rot[0]: c, s = math.cos(rot[0]), math.sin(rot[0]); y, z = y * c - z * s, y * s + z * c
    if rot[1]: c, s = math.cos(rot[1]), math.sin(rot[1]); x, z = x * c + z * s, -x * s + z * c
    if rot[2]: c, s = math.cos(rot[2]), math.sin(rot[2]); x, y = x * c - y * s, x * s + y * c
    return (x, y, z)

def _rot_axis(v, axis, ang):
    c, s, ax = math.cos(ang), math.sin(ang), _vnorm(axis)
    return _vadd(_vadd(_vmul(v, c), _vmul(_vcross(ax, v), s)), _vmul(ax, _vdot(ax, v) * (1.0 - c)))

def compute_smooth_normals(positions: list[tuple], indices: list[int]) -> list[tuple]:
    acc = [[0.0, 0.0, 0.0] for _ in positions]
    for i in range(0, len(indices), 3):
        a, b, c = indices[i], indices[i + 1], indices[i + 2]
        n = _vcross(_vsub(positions[b], positions[a]), _vsub(positions[c], positions[a]))
        for k in (a, b, c): acc[k][0] += n[0]; acc[k][1] += n[1]; acc[k][2] += n[2]
    return [_vnorm(tuple(n)) for n in acc]

def _grid_idx(rows: int, segs: int, base: int = 0, flip: bool = False) -> list[int]:
    out, cols = [], segs + 1
    for r in range(rows):
        for c in range(segs):
            a, b, cc, d = base + r * cols + c, base + r * cols + c + 1, base + (r + 1) * cols + c + 1, base + (r + 1) * cols + c
            out.extend((a, cc, b, a, d, cc) if flip else (a, b, cc, a, cc, d))
    return out

def _xform(mesh: dict, pos=(0.0, 0.0, 0.0), rot=(0.0, 0.0, 0.0), scale=(1.0, 1.0, 1.0)) -> dict:
    sx, sy, sz = (scale, scale, scale) if isinstance(scale, (int, float)) else scale
    inv = (1.0 / (sx or 1.0), 1.0 / (sy or 1.0), 1.0 / (sz or 1.0))
    pts = [_vadd(_rot_xyz((p[0] * sx, p[1] * sy, p[2] * sz), rot), pos) for p in mesh["positions"]]
    nrm = [_vnorm(_rot_xyz((n[0] * inv[0], n[1] * inv[1], n[2] * inv[2]), rot)) for n in mesh["normals"]]
    idx = list(mesh["indices"])
    if sx * sy * sz < 0:
        for i in range(0, len(idx), 3): idx[i + 1], idx[i + 2] = idx[i + 2], idx[i + 1]
    return {"positions": pts, "normals": nrm, "uvs": list(mesh["uvs"]), "indices": idx}

def _merge(meshes: Iterable[dict]) -> dict:
    pts, nrm, uvs, idx = [], [], [], []
    for m in meshes:
        b = len(pts); pts.extend(m["positions"]); nrm.extend(m["normals"]); uvs.extend(m["uvs"])
        idx.extend(i + b for i in m["indices"])
    return {"positions": pts, "normals": nrm, "uvs": uvs, "indices": idx}

def _mat(name: str, color, metal=0.1, rough=0.35, emissive=None, alpha=None, double=False) -> dict:
    m = {"name": name, "baseColorFactor": list(color), "metallicFactor": metal, "roughnessFactor": rough}
    if emissive: m["emissiveFactor"] = list(emissive)
    if alpha: m["alphaMode"] = alpha
    if double: m["doubleSided"] = True
    return m

# --- Standards-Compliant Binary glTF 2.0 Encoder -------------------------------------------------
def write_glb(primitives: list[dict], out_path: Path | str, *, asset_name: str = "SadeqStudioAsset") -> dict:
    """Encode multi-material indexed PBR primitives into a standards-compliant glTF 2.0 .glb."""
    if not primitives: raise ValueError("write_glb requires at least one primitive")
    out_p = Path(out_path); out_p.parent.mkdir(parents=True, exist_ok=True)
    bin_buf, bvs, accs, mats, gprims, images, textures, samplers = bytearray(), [], [], [], [], [], [], []
    gmin, gmax, total_tris, total_verts = [math.inf] * 3, [-math.inf] * 3, 0, 0
    def push_bv(data: bytes, target: int | None = None) -> int:
        if len(bin_buf) % 4: bin_buf.extend(b"\x00" * (4 - len(bin_buf) % 4))
        bv = {"buffer": 0, "byteOffset": len(bin_buf), "byteLength": len(data), **({"target": target} if target else {})}
        bin_buf.extend(data); bvs.append(bv); return len(bvs) - 1
    def push_acc(bv: int, comp: int, count: int, kind: str, mn=None, mx=None) -> int:
        accs.append({"bufferView": bv, "componentType": comp, "count": count, "type": kind, **({"min": mn, "max": mx} if mn is not None else {})})
        return len(accs) - 1
    for pi, p in enumerate(primitives):
        pts, idx = [tuple(map(float, v)) for v in p["positions"]], [int(i) for i in p["indices"]]
        if not pts or not idx or len(idx) % 3: raise ValueError(f"Primitive {pi} invalid")
        nrm = [_vnorm(v) for v in (p.get("normals") or compute_smooth_normals(pts, idx))]
        if p.get("uvs"): uvs = [tuple(map(float, uv)) for uv in p["uvs"]]
        else:
            xs, ys = [v[0] for v in pts], [v[1] for v in pts]
            mx, my, dx, dy = min(xs), min(ys), (max(xs) - min(xs)) or 1.0, (max(ys) - min(ys)) or 1.0
            uvs = [((v[0] - mx) / dx, 1.0 - (v[1] - my) / dy) for v in pts]
        pmin, pmax, n_v = [min(v[k] for v in pts) for k in range(3)], [max(v[k] for v in pts) for k in range(3)], len(pts)
        for k in range(3): gmin[k], gmax[k] = min(gmin[k], pmin[k]), max(gmax[k], pmax[k])
        p_acc = push_acc(push_bv(struct.pack(f"<{n_v * 3}f", *(c for v in pts for c in v)), 34962), 5126, n_v, "VEC3", pmin, pmax)
        n_acc = push_acc(push_bv(struct.pack(f"<{n_v * 3}f", *(c for v in nrm for c in v)), 34962), 5126, n_v, "VEC3")
        u_acc = push_acc(push_bv(struct.pack(f"<{n_v * 2}f", *(c for uv in uvs for c in uv)), 34962), 5126, n_v, "VEC2")
        i_acc = push_acc(push_bv(struct.pack(f"<{len(idx)}I", *idx), 34963), 5125, len(idx), "SCALAR")
        ms = dict(p.get("material") or {})
        base = [float(c) for c in ms.get("baseColorFactor", [0.85, 0.85, 0.85, 1.0])]
        pbr = {"baseColorFactor": base, "metallicFactor": float(ms.get("metallicFactor", 0.1)), "roughnessFactor": float(ms.get("roughnessFactor", 0.35))}
        png = ms.get("baseColorTexturePng") or ms.get("baseColorTexture")
        if isinstance(png, (bytes, bytearray)) and png:
            if not samplers: samplers.append({"magFilter": 9729, "minFilter": 9987, "wrapS": 33071, "wrapT": 33071})
            images.append({"bufferView": push_bv(bytes(png), None), "mimeType": "image/png"})
            textures.append({"sampler": 0, "source": len(images) - 1}); pbr["baseColorTexture"] = {"index": len(textures) - 1}
        amode = ms.get("alphaMode") or ("BLEND" if base[3] < 0.999 else "OPAQUE")
        mat = {"name": ms.get("name", f"{asset_name}_mat_{pi}"), "pbrMetallicRoughness": pbr, "alphaMode": amode}
        if amode == "MASK": mat["alphaCutoff"] = float(ms.get("alphaCutoff", 0.25))
        if ms.get("emissiveFactor"): mat["emissiveFactor"] = [float(c) for c in ms["emissiveFactor"]]
        if ms.get("doubleSided"): mat["doubleSided"] = True
        mats.append(mat); total_tris += len(idx) // 3; total_verts += n_v
        gprims.append({"attributes": {"POSITION": p_acc, "NORMAL": n_acc, "TEXCOORD_0": u_acc}, "indices": i_acc, "material": len(mats) - 1, "mode": 4})
    if len(bin_buf) % 4: bin_buf.extend(b"\x00" * (4 - len(bin_buf) % 4))
    gltf = {"asset": {"version": "2.0", "generator": "Sadeq Studio glb_foundry v0.29.0"}, "scene": 0,
            "scenes": [{"name": asset_name, "nodes": [0]}], "nodes": [{"name": asset_name, "mesh": 0}],
            "meshes": [{"name": asset_name, "primitives": gprims}], "materials": mats,
            "accessors": accs, "bufferViews": bvs, "buffers": [{"byteLength": len(bin_buf)}]}
    if images: gltf["images"], gltf["textures"], gltf["samplers"] = images, textures, samplers
    jbytes = bytearray(json.dumps(gltf, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))
    if len(jbytes) % 4: jbytes.extend(b" " * (4 - len(jbytes) % 4))
    total_len = 28 + len(jbytes) + len(bin_buf)
    with out_p.open("wb") as fh:
        fh.write(struct.pack("<IIIII", GLB_MAGIC, GLB_VERSION, total_len, len(jbytes), CHUNK_JSON))
        fh.write(jbytes); fh.write(struct.pack("<II", len(bin_buf), CHUNK_BIN)); fh.write(bin_buf)
    return {"path": str(out_p), "asset_name": asset_name, "bytes": total_len, "triangles": total_tris,
            "vertices": total_verts, "materials": len(mats), "textures": len(textures), "bounds": {"min": gmin, "max": gmax}}

# --- Parametric 3D Mesh Primitives ---------------------------------------------------------------
def make_lathe(profile: list[tuple[float, float]], segments: int = 48, cap_bottom: bool = True, cap_top: bool = True) -> dict:
    """Revolve a 2D (radius, y) profile around Y with seam-free analytical smooth normals."""
    m, cols, arc = len(profile), segments + 1, [0.0]
    for j in range(1, m): arc.append(arc[-1] + math.hypot(profile[j][0] - profile[j - 1][0], profile[j][1] - profile[j - 1][1]))
    tot, pts, nrm, uvs, idx = arc[-1] or 1.0, [], [], [], []
    for j, (r, y) in enumerate(profile):
        j0, j1 = max(0, j - 1), min(m - 1, j + 1)
        dr, dy = profile[j1][0] - profile[j0][0], profile[j1][1] - profile[j0][1]
        ln = math.hypot(dr, dy) or 1.0
        nr, ny, v = dy / ln, -dr / ln, 1.0 - arc[j] / tot
        for i in range(cols):
            ct, st = math.cos(TAU * i / segments), math.sin(TAU * i / segments)
            pts.append((r * ct, y, -r * st)); nrm.append(_vnorm((nr * ct, ny, -nr * st))); uvs.append((i / segments, v))
    for j in range(m - 1):
        for i in range(segments):
            a, b, c, d = j * cols + i, j * cols + i + 1, (j + 1) * cols + i + 1, (j + 1) * cols + i
            if profile[j][0] > 1e-6: idx.extend((a, b, c))
            if profile[j + 1][0] > 1e-6: idx.extend((a, c, d))
    for flag, (r, y), ny, flip in ((cap_bottom, profile[0], -1.0, True), (cap_top, profile[-1], 1.0, False)):
        if flag and r > 1e-6:
            ci = len(pts); pts.append((0.0, y, 0.0)); nrm.append((0.0, ny, 0.0)); uvs.append((0.5, 0.5)); r0 = len(pts)
            for i in range(cols):
                ct, st = math.cos(TAU * i / segments), math.sin(TAU * i / segments)
                pts.append((r * ct, y, -r * st)); nrm.append((0.0, ny, 0.0)); uvs.append((0.5 + 0.5 * ct, 0.5 - 0.5 * st))
            for i in range(segments): idx.extend((ci, r0 + i + 1, r0 + i) if flip else (ci, r0 + i, r0 + i + 1))
    return {"positions": pts, "normals": nrm, "uvs": uvs, "indices": idx}

def _catmull_rom(ctrl: list[tuple], samples: int, closed: bool) -> list[tuple]:
    n, segs, out = len(ctrl), len(ctrl) if closed else len(ctrl) - 1, []
    for k in range(samples if closed else samples + 1):
        u = (k / samples) * segs
        i, t = (int(u) % n, u - int(u)) if closed else (min(int(u), n - 2), 1.0 if k == samples else u - int(u))
        p0, p1 = ctrl[(i - 1) % n if closed else max(0, i - 1)], ctrl[i]
        p2, p3 = ctrl[(i + 1) % n if closed else min(n - 1, i + 1)], ctrl[(i + 2) % n if closed else min(n - 1, i + 2)]
        t2, t3 = t * t, t * t * t
        out.append(tuple(0.5 * (2 * p1[c] + (p2[c] - p0[c]) * t + (2 * p0[c] - 5 * p1[c] + 4 * p2[c] - p3[c]) * t2
                                + (3 * p1[c] - p0[c] - 3 * p2[c] + p3[c]) * t3) for c in range(3)))
    return out

def make_swept_tube(
    points: list[tuple], radius: float = 0.1, tubular_segments: int | None = None,
    radial_segments: int = 20, closed: bool = False, cap_ends: bool = True,
    radius_fn: Callable[[float], float] | None = None, scale_xy: tuple[float, float] = (1.0, 1.0),
) -> dict:
    """Sweep a circular/elliptical tube along a 3D spline with a twist-free Bishop frame."""
    spine = _catmull_rom(points, tubular_segments, closed) if tubular_segments else list(points)
    m = len(spine)
    tans = [_vnorm(_vsub(spine[(k + 1) % m if closed else min(m - 1, k + 1)], spine[(k - 1) % m if closed else max(0, k - 1)])) for k in range(m)]
    norms = [_vnorm(_vcross(tans[0], (0.0, 0.0, 1.0) if abs(tans[0][2]) < 0.9 else (1.0, 0.0, 0.0)))]
    for k in range(1, m):
        ax, np = _vcross(tans[k - 1], tans[k]), norms[-1]
        if math.hypot(*ax) > 1e-8: np = _rot_axis(np, ax, math.acos(max(-1.0, min(1.0, _vdot(tans[k - 1], tans[k])))))
        norms.append(_vnorm(_vsub(np, _vmul(tans[k], _vdot(np, tans[k])))))
    if closed:
        ax = _vcross(tans[-1], tans[0])
        ne = _rot_axis(norms[-1], ax, math.acos(max(-1.0, min(1.0, _vdot(tans[-1], tans[0]))))) if math.hypot(*ax) > 1e-8 else norms[-1]
        tw = math.atan2(_vdot(ne, _vcross(tans[0], norms[0])), _vdot(ne, norms[0]))
        norms = [_rot_axis(norms[k], tans[k], -tw * (k / m)) for k in range(m)]
    rings, sx, sy, cols = (m + 1 if closed else m), scale_xy[0], scale_xy[1], radial_segments + 1
    rads = [radius * (radius_fn(k / max(1, rings - 1)) if radius_fn else 1.0) for k in range(rings)]
    pts, nrm, uvs = [], [], []
    for k in range(rings):
        ki = k % m; c, tk, nk, bk, rk = spine[ki], tans[ki], norms[ki], _vcross(tans[ki], norms[ki]), rads[k]
        k0, k1 = (k - 1) % m if closed else max(0, k - 1), (k + 1) % m if closed else min(rings - 1, k + 1)
        dr_ds = (rads[k1] - rads[k0]) / (math.hypot(*_vsub(spine[k1 % m], spine[k0 % m])) or 1.0)
        for j in range(cols):
            ca, sa = math.cos(TAU * j / radial_segments), math.sin(TAU * j / radial_segments)
            pts.append(_vadd(c, _vadd(_vmul(nk, ca * rk * sx), _vmul(bk, sa * rk * sy))))
            nrm.append(_vnorm(_vsub(_vnorm(_vadd(_vmul(nk, ca / sx), _vmul(bk, sa / sy))), _vmul(tk, dr_ds))))
            uvs.append((k / max(1, rings - 1), j / radial_segments))
    idx = _grid_idx(rings - 1, radial_segments)
    def _m(c, tk, nk, bk, rk, sgn, base):
        for s in range(5):
            cp, sp = math.cos(math.pi * 0.125 * s), math.sin(math.pi * 0.125 * s)
            for j in range(cols):
                ca, sa = math.cos(TAU * j / radial_segments), math.sin(TAU * j / radial_segments)
                pts.append(_vadd(c, _vadd(_vmul(_vadd(_vmul(nk, ca * sx), _vmul(bk, sa * sy)), rk * cp), _vmul(tk, sgn * rk * sp))))
                nrm.append(_vnorm(_vadd(_vmul(_vnorm(_vadd(_vmul(nk, ca / sx), _vmul(bk, sa / sy))), cp), _vmul(tk, sgn * sp)))); uvs.append((0.5, 0.5))
        idx.extend(_grid_idx(4, radial_segments, base, flip=(sgn < 0)))
    if cap_ends and not closed:
        for ek, sgn in ((0, -1.0), (m - 1, 1.0)): _m(spine[ek], tans[ek], norms[ek], _vcross(tans[ek], norms[ek]), rads[ek], sgn, len(pts))
    return {"positions": pts, "normals": nrm, "uvs": uvs, "indices": idx}

def _ear_clip(poly: list[tuple[float, float]]) -> list[tuple[int, int, int]]:
    a2 = lambda p, q, r: (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
    rem, tris, guard = list(range(len(poly))), [], len(poly) * len(poly) + 8
    while len(rem) > 3 and guard > 0:
        guard -= 1
        for k in range(len(rem)):
            i0, i1, i2 = rem[k - 1], rem[k], rem[(k + 1) % len(rem)]
            a, b, c = poly[i0], poly[i1], poly[i2]
            if a2(a, b, c) > 1e-10 and not any(a2(a, b, poly[j]) >= -1e-9 and a2(b, c, poly[j]) >= -1e-9 and a2(c, a, poly[j]) >= -1e-9 for j in rem if j not in (i0, i1, i2)):
                tris.append((i0, i1, i2)); rem.pop(k); break
        else: tris.append((rem[0], rem[1], rem[2])); rem.pop(1)
    if len(rem) == 3: tris.append((rem[0], rem[1], rem[2]))
    return tris

def make_extruded_poly(poly_2d: list[tuple[float, float]], depth: float = 0.2, bevel: float = 0.03, bevel_segments: int = 3) -> dict:
    """Extrude any simple 2D polygon (convex or concave) along Z with smooth rounded bevels."""
    pts2 = list(poly_2d)
    if sum(pts2[i][0] * pts2[(i + 1) % len(pts2)][1] - pts2[(i + 1) % len(pts2)][0] * pts2[i][1] for i in range(len(pts2))) < 0: pts2.reverse()
    n, hd, en, vn = len(pts2), depth * 0.5, [], []
    for i in range(n):
        dx, dy = pts2[(i + 1) % n][0] - pts2[i][0], pts2[(i + 1) % n][1] - pts2[i][1]
        ln = math.hypot(dx, dy) or 1.0; en.append((dy / ln, -dx / ln))
    for i in range(n):
        bx, by = en[i - 1][0] + en[i][0], en[i - 1][1] + en[i][1]
        ln = math.hypot(bx, by) or 1.0; bx, by = bx / ln, by / ln
        mt = min(1.55, 1.0 / max(0.45, bx * en[i - 1][0] + by * en[i - 1][1])); vn.append((bx * mt, by * mt, bx, by))
    bs = max(1, bevel_segments) if bevel > 1e-6 else 0
    layers = ([(hd + bevel * math.cos(math.pi * 0.5 * s / bs), -bevel * (1 - math.sin(math.pi * 0.5 * s / bs)), math.sin(math.pi * 0.5 * s / bs), math.cos(math.pi * 0.5 * s / bs)) for s in range(bs + 1)]
              + [(-hd - bevel * math.sin(math.pi * 0.5 * s / bs), -bevel * (1 - math.cos(math.pi * 0.5 * s / bs)), math.cos(math.pi * 0.5 * s / bs), -math.sin(math.pi * 0.5 * s / bs)) for s in range(bs + 1)]) if bs else [(hd, 0.0, 1.0, 0.0), (-hd, 0.0, 1.0, 0.0)]
    xs, ys = [p[0] for p in pts2], [p[1] for p in pts2]
    mx, my, dx, dy = min(xs), min(ys), (max(xs) - min(xs)) or 1.0, (max(ys) - min(ys)) or 1.0
    pts, nrm, uvs, idx = [], [], [], []
    fpoly = [(pts2[i][0] + vn[i][0] * layers[0][1], pts2[i][1] + vn[i][1] * layers[0][1]) for i in range(n)]
    tris = _ear_clip(fpoly)
    for zc, nz, flip in ((layers[0][0], 1.0, False), (layers[-1][0], -1.0, True)):
        b = len(pts)
        for px, py in fpoly: pts.append((px, py, zc)); nrm.append((0.0, 0.0, nz)); uvs.append(((px - mx) / dx, 1.0 - (py - my) / dy))
        for t0, t1, t2 in tris: idx.extend((b + t0, b + t2, b + t1) if flip else (b + t0, b + t1, b + t2))
    rb = len(pts)
    for li, (z, off, nr, nz) in enumerate(layers):
        for i in range(n + 1):
            ii = i % n; pts.append((pts2[ii][0] + vn[ii][0] * off, pts2[ii][1] + vn[ii][1] * off, z))
            nrm.append(_vnorm((vn[ii][2] * nr, vn[ii][3] * nr, nz))); uvs.append((i / n, li / max(1, len(layers) - 1)))
    idx.extend(_grid_idx(len(layers) - 1, n, rb, flip=True))
    return {"positions": pts, "normals": nrm, "uvs": uvs, "indices": idx}

def make_box(w: float = 1.0, h: float = 1.0, d: float = 1.0, bevel: float = 0.0, bevel_segments: int = 3, center=(0.0, 0.0, 0.0)) -> dict:
    """Create a sharp or CNC-beveled 3D box with exact analytical outward normals."""
    hx, hy, hz = w * 0.5, h * 0.5, d * 0.5
    r = max(0.0, min(bevel, hx * 0.92, hy * 0.92, hz * 0.92))
    ix, iy, iz, s = hx - r, hy - r, hz - r, max(2, bevel_segments)
    tp = ([-1.0 + (k / s) * 0.28 for k in range(s)] + [0.0] + [1.0 - (k / s) * 0.28 for k in reversed(range(s))]) if r > 1e-6 else [-1.0, 1.0]
    faces = [((0, 0, 1), (1, 0, 0), (0, 1, 0)), ((0, 0, -1), (-1, 0, 0), (0, 1, 0)), ((1, 0, 0), (0, 0, -1), (0, 1, 0)),
             ((-1, 0, 0), (0, 0, 1), (0, 1, 0)), ((0, 1, 0), (1, 0, 0), (0, 0, -1)), ((0, -1, 0), (1, 0, 0), (0, 0, 1))]
    pts, nrm, uvs, idx = [], [], [], []
    for fn, fu, fv in faces:
        base = len(pts)
        for tv in tp:
            for tu in tp:
                px, py, pz = (fn[0] + fu[0] * tu + fv[0] * tv) * hx, (fn[1] + fu[1] * tu + fv[1] * tv) * hy, (fn[2] + fu[2] * tu + fv[2] * tv) * hz
                if r > 1e-6:
                    qx, qy, qz = max(-ix, min(ix, px)), max(-iy, min(iy, py)), max(-iz, min(iz, pz))
                    dn = _vnorm((px - qx, py - qy, pz - qz), fn); px, py, pz = qx + dn[0] * r, qy + dn[1] * r, qz + dn[2] * r
                else: dn = tuple(map(float, fn))
                pts.append((px + center[0], py + center[1], pz + center[2])); nrm.append(dn); uvs.append((0.5 * (tu + 1), 0.5 * (1 - tv)))
        idx.extend(_grid_idx(len(tp) - 1, len(tp) - 1, base))
    return {"positions": pts, "normals": nrm, "uvs": uvs, "indices": idx}

def make_sphere(radius: float = 0.5, width_segments: int = 32, height_segments: int = 20, center=(0.0, 0.0, 0.0), scale=(1.0, 1.0, 1.0)) -> dict:
    """Create a smooth UV sphere/ellipsoid with analytical outward normals."""
    sx, sy, sz, cols, pts, nrm, uvs, idx = scale[0], scale[1], scale[2], width_segments + 1, [], [], [], []
    for r in range(height_segments + 1):
        sp, cp = math.sin(math.pi * r / height_segments), math.cos(math.pi * r / height_segments)
        for c in range(cols):
            ct, st = math.cos(TAU * c / width_segments), math.sin(TAU * c / width_segments)
            nx, ny, nz = sp * ct, cp, -sp * st
            pts.append((center[0] + radius * nx * sx, center[1] + radius * ny * sy, center[2] + radius * nz * sz))
            nrm.append(_vnorm((nx / (sx or 1.0), ny / (sy or 1.0), nz / (sz or 1.0)))); uvs.append((c / width_segments, r / height_segments))
    for r in range(height_segments):
        for c in range(width_segments):
            a, b, cc, d = r * cols + c, (r + 1) * cols + c, (r + 1) * cols + c + 1, r * cols + c + 1
            if r: idx.extend((a, b, d))
            if r != height_segments - 1: idx.extend((d, b, cc))
    return {"positions": pts, "normals": nrm, "uvs": uvs, "indices": idx}

# --- 10 Categorized True 360° PBR Studio Models --------------------------------------------------
def _build_chess_knight_amber() -> list[dict]:
    base = make_lathe([(0.46, -0.82), (0.48, -0.76), (0.42, -0.68), (0.44, -0.64), (0.34, -0.54), (0.36, -0.46), (0.28, -0.36)], 44)
    body = make_swept_tube([(0, -0.38, -0.02), (0, -0.10, -0.08), (0, 0.22, -0.15), (0, 0.52, -0.02), (0, 0.46, 0.22), (0, 0.26, 0.42)], 0.24, 34, 24, radius_fn=lambda t: 1.08 - 0.52 * t + 0.16 * math.sin(t * math.pi), scale_xy=(0.70, 1.0))
    mane = _xform(make_extruded_poly([(-0.08, -0.30), (-0.28, -0.05), (-0.34, 0.28), (-0.24, 0.56), (-0.06, 0.66), (-0.12, 0.34), (-0.06, 0.0)], 0.06, 0.02, 2), rot=(0, -math.pi * 0.5, 0))
    ears = [_xform(make_swept_tube([(0, 0, 0), (0, 0.18, -0.02)], 0.055, 8, 12, radius_fn=lambda t: 1 - 0.72 * t), pos=(s * 0.09, 0.54, -0.04), rot=(-0.2, 0, -s * 0.22)) for s in (-1.0, 1.0)]
    return [{**_merge([base, body, mane, *ears]), "material": _mat("MoltenAmberGlass", (0.96, 0.55, 0.12, 0.78), 0.08, 0.10, (0.16, 0.06, 0.01), "BLEND", True)},
            {**make_lathe([(0.485, -0.78), (0.49, -0.72), (0.45, -0.69)], 44, False, False), "material": _mat("WeightedBronzeRim", (0.24, 0.17, 0.11, 1.0), 0.92, 0.24)}]

def _build_chess_pawn_marble() -> list[dict]:
    prof = [(0.44, -0.82), (0.46, -0.76), (0.40, -0.68), (0.42, -0.63), (0.31, -0.52), (0.24, -0.30), (0.16, 0.02), (0.14, 0.18), (0.26, 0.22), (0.25, 0.28), (0.14, 0.31)]
    prof += [(max(0.0, 0.24 * math.cos(-math.pi * 0.44 + math.pi * 0.94 * k / 14)), 0.54 + 0.24 * math.sin(-math.pi * 0.44 + math.pi * 0.94 * k / 14)) for k in range(1, 15)]
    return [{**make_lathe(prof, 52), "material": _mat("CarraraMarble", (0.95, 0.93, 0.89, 1.0), 0.04, 0.16)},
            {**make_lathe([(0.445, -0.74), (0.455, -0.70), (0.425, -0.68)], 48, False, False), "material": _mat("BrushedGoldRing", (0.95, 0.78, 0.35, 1.0), 0.96, 0.18)}]

def _build_hourglass_emerald() -> list[dict]:
    cp = [(0.52, 0.0), (0.54, 0.04), (0.50, 0.10), (0.44, 0.12)]
    caps = [_xform(make_lathe(cp, 40), pos=(0, -0.80, 0)), _xform(make_lathe([(r, -y) for r, y in reversed(cp)], 40), pos=(0, 0.80, 0))]
    rods = [make_swept_tube([(0.46 * math.cos(a), -0.74, -0.46 * math.sin(a)), (0.46 * math.cos(a), 0.74, -0.46 * math.sin(a))], 0.028, 6, 12, cap_ends=False) for a in (0.0, TAU / 3, 2 * TAU / 3)]
    bulb = make_lathe([(0.05 + 0.33 * (math.sin(math.pi * i / 28) ** 0.75) * (0.22 + 0.78 * abs(math.cos(math.pi * i / 28))), -0.68 + 1.36 * i / 28) for i in range(29)], 44, False, False)
    sand = _merge([make_lathe([(0.34, -0.66), (0.26, -0.52), (0.12, -0.34), (0.01, -0.22)], 32), make_lathe([(0.02, 0.04), (0.14, 0.24), (0.29, 0.42), (0.25, 0.45)], 32), make_swept_tube([(0, 0.05, 0), (0, -0.24, 0)], 0.014, 6, 10)])
    return [{**_merge(caps + rods), "material": _mat("BrushedTitanium", (0.78, 0.82, 0.88, 1.0), 0.92, 0.20)},
            {**sand, "material": _mat("EmeraldSandGlow", (0.06, 0.86, 0.54, 1.0), 0.06, 0.36, (0.04, 0.48, 0.28))},
            {**bulb, "material": _mat("CrystalGlass", (0.86, 0.98, 0.95, 0.30), 0.05, 0.06, alpha="BLEND", double=True)}]

def _build_mech_keycap_obsidian() -> list[dict]:
    sq = lambda th, w: (math.copysign(abs(math.cos(th)) ** 0.42, math.cos(th)) * w, -math.copysign(abs(math.sin(th)) ** 0.42, math.sin(th)) * w)
    pts, uvs, rn, segs = [], [], 10, 48
    for r in range(rn + 1):
        t = r / rn; y = (-0.34 + 0.68 * t) if t <= 0.72 else (0.34 - 0.11 * (t - 0.72) / 0.28); w = (0.56 - 0.13 * t / 0.72) if t <= 0.72 else 0.43 * (1 - (t - 0.72) / 0.28)
        for i in range(segs + 1): x, z = sq(TAU * i / segs, w); pts.append((x, y, z)); uvs.append((i / segs, t))
    idx = _grid_idx(rn, segs); cap = {"positions": pts, "normals": compute_smooth_normals(pts, idx), "uvs": uvs, "indices": idx}
    led_pts = [(sq(TAU * i / 36, 0.56)[0], -0.35, sq(TAU * i / 36, 0.56)[1]) for i in range(36)]
    star = [(math.cos(TAU * i / 8) * (0.20 if i % 2 == 0 else 0.065), math.sin(TAU * i / 8) * (0.20 if i % 2 == 0 else 0.065)) for i in range(8)]
    return [{**_merge([cap, make_box(1.06, 0.14, 1.06, 0.05, center=(0, -0.42, 0))]), "material": _mat("MatteObsidian", (0.09, 0.10, 0.13, 1.0), 0.18, 0.46)},
            {**make_swept_tube(led_pts, 0.038, radial_segments=14, closed=True), "material": _mat("CoralAmberLED", (1.0, 0.44, 0.18, 1.0), 0.0, 0.25, (0.95, 0.32, 0.10))},
            {**_xform(make_extruded_poly(star, 0.04, 0.012, 2), pos=(0, 0.25, 0), rot=(-math.pi * 0.5, 0, 0)), "material": _mat("BrushedSilverEmblem", (0.92, 0.94, 0.98, 1.0), 0.95, 0.16)}]

def _build_neural_core_star() -> list[dict]:
    poly = [(math.cos(TAU * i / 16) * (0.78 if i % 2 == 0 else 0.30), math.sin(TAU * i / 16) * (0.78 if i % 2 == 0 else 0.30)) for i in range(16)]
    halo = _xform(make_swept_tube([(0.56 * math.cos(TAU * i / 48), 0, -0.56 * math.sin(TAU * i / 48)) for i in range(48)], 0.032, radial_segments=16, closed=True), rot=(0.45, 0, 0.32))
    return [{**_merge([make_extruded_poly(poly, 0.14, 0.04, 3), halo]), "material": _mat("BrushedTitaniumStar", (0.83, 0.87, 0.93, 1.0), 0.94, 0.18)},
            {**make_sphere(0.24, 28, 18), "material": _mat("MoltenAmberCore", (1.0, 0.62, 0.18, 1.0), 0.10, 0.20, (0.92, 0.42, 0.06))}]

def _build_cursor_mercury() -> list[dict]:
    return [{**make_extruded_poly([(-0.34, 0.72), (-0.34, -0.44), (-0.06, -0.20), (0.12, -0.68), (0.29, -0.60), (0.11, -0.14), (0.46, -0.12)], 0.14, 0.038, 3), "material": _mat("LiquidMercuryChrome", (0.93, 0.95, 0.98, 1.0), 1.0, 0.06)}]

def _build_arabic_question_gold() -> list[dict]:
    ctrl = [(0.30, 0.44, 0.0), (0.18, 0.74, 0.05), (-0.22, 0.74, 0.07), (-0.34, 0.42, 0.04), (-0.08, 0.14, 0.01), (0.0, -0.18, 0.0)]
    dot = _xform(make_lathe([(0.0, -0.16), (0.15, 0.0), (0.0, 0.16)], 4, False, False), pos=(0, -0.52, 0.01), rot=(0, math.pi * 0.25, 0))
    return [{**_merge([make_swept_tube(ctrl, 0.115, 44, 20), dot]), "material": _mat("BrushedGold24K", (0.96, 0.78, 0.34, 1.0), 0.96, 0.18)}]

def _build_chrome_zero_ring() -> list[dict]:
    return [{**make_swept_tube([(0.44 * math.cos(TAU * i / 64), 0.70 * math.sin(TAU * i / 64), 0.0) for i in range(64)], 0.135, radial_segments=24, closed=True), "material": _mat("DarkChromeGunmetal", (0.24, 0.27, 0.33, 1.0), 0.98, 0.10)}]

def _build_cinema_camera_rig() -> list[dict]:
    body = _merge([make_box(0.84, 0.56, 0.92, 0.06, center=(0, -0.02, -0.10)), make_swept_tube([(0, 0.26, 0.24), (0, 0.48, 0.20), (0, 0.48, -0.34), (0, 0.26, -0.38)], 0.045, 22, 14)])
    lens = _xform(make_lathe([(0.24, 0), (0.26, 0.06), (0.26, 0.20), (0.28, 0.24), (0.28, 0.36), (0.25, 0.40), (0.29, 0.46), (0.29, 0.56), (0.23, 0.56)], 40, False, True), pos=(0, -0.02, 0.36), rot=(math.pi * 0.5, 0, 0))
    return [{**body, "material": _mat("AnodizedCinemaBlack", (0.10, 0.11, 0.13, 1.0), 0.32, 0.46)},
            {**lens, "material": _mat("BrushedLensMetal", (0.34, 0.37, 0.42, 1.0), 0.88, 0.24)},
            {**make_sphere(0.21, 24, 14, (0, -0.02, 0.89), (1, 1, 0.24)), "material": _mat("OpticalCoatedGlass", (0.20, 0.46, 0.78, 0.58), 0.10, 0.04, alpha="BLEND")},
            {**make_sphere(0.036, 14, 10, (0.30, 0.16, 0.36)), "material": _mat("RecTallyCrimson", (0.95, 0.12, 0.14, 1.0), 0.0, 0.25, (0.95, 0.08, 0.08))}]

def _build_luxury_perfume_flacon() -> list[dict]:
    gold_m = _merge([make_lathe([(0.16, 0.36), (0.16, 0.46), (0.22, 0.48), (0.22, 0.84), (0.20, 0.87)], 36), make_box(0.46, 0.28, 0.022, 0.006, center=(0, -0.14, 0.255))])
    return [{**gold_m, "material": _mat("Gold24KCap", (0.96, 0.79, 0.36, 1.0), 0.96, 0.16)},
            {**make_box(0.68, 0.74, 0.34, 0.04, center=(0, -0.20, 0)), "material": _mat("AmberPerfumeElixir", (0.90, 0.56, 0.14, 0.78), 0.04, 0.12, alpha="BLEND")},
            {**make_box(0.86, 1.02, 0.50, 0.09, center=(0, -0.14, 0)), "material": _mat("CrystalFlacon", (0.94, 0.86, 0.72, 0.38), 0.05, 0.05, alpha="BLEND", double=True)}]

DEFAULT_GLB_SPECS: list[tuple[str, str, str, str, Callable[[], list[dict]]]] = [
    ("chess_knight_amber", "chess_knight_amber.glb", "حصان شطرنج كهرماني", "metaphor", _build_chess_knight_amber),
    ("chess_pawn_marble", "chess_pawn_marble.glb", "بيدق شطرنج رخامي", "metaphor", _build_chess_pawn_marble),
    ("hourglass_emerald", "hourglass_emerald.glb", "ساعة رملية زمردية", "time", _build_hourglass_emerald),
    ("mech_keycap_obsidian", "mech_keycap_obsidian.glb", "مفتاح ميكانيكي أوبسيديان", "tech", _build_mech_keycap_obsidian),
    ("neural_core_star", "neural_core_star.glb", "نواة ذكاء اصطناعي نجمية", "ai", _build_neural_core_star),
    ("cursor_mercury", "cursor_mercury.glb", "مؤشر زئبقي كروم", "ui", _build_cursor_mercury),
    ("arabic_question_gold", "arabic_question_gold.glb", "علامة استفهام ذهبية", "typography", _build_arabic_question_gold),
    ("chrome_zero_ring", "chrome_zero_ring.glb", "حلقة صفر كروم داكن", "typography", _build_chrome_zero_ring),
    ("cinema_camera_rig", "cinema_camera_rig.glb", "كاميرا سينمائية احترافية", "studio", _build_cinema_camera_rig),
    ("luxury_perfume_flacon", "luxury_perfume_flacon.glb", "زجاجة عطر فاخرة", "ecommerce", _build_luxury_perfume_flacon),
]

# --- Library Management & Image-to-3D Relief Converter -------------------------------------------
def ensure_default_glb_library(library_dir: Path | str, *, force: bool = False) -> dict:
    """Generate the 10 default true-360° PBR .glb studio assets and write catalog.json."""
    root = Path(library_dir); root.mkdir(parents=True, exist_ok=True)
    cat_path, prev, assets = root / "catalog.json", {}, []
    if not force and cat_path.is_file():
        try: prev = {a["id"]: a for a in json.loads(cat_path.read_text("utf-8")).get("assets", [])}
        except Exception: prev = {}
    for aid, fname, title_ar, cat, builder in DEFAULT_GLB_SPECS:
        fp = root / fname
        if not force and fp.is_file() and aid in prev and prev[aid].get("bytes") == fp.stat().st_size:
            assets.append(dict(prev[aid]))
        else:
            meta = write_glb(builder(), fp, asset_name=aid)
            assets.append({"id": aid, "filename": fname, "title_ar": title_ar, "category": cat, "bytes": meta["bytes"],
                           "triangles": meta["triangles"], "materials": meta["materials"], "url": f"/3d-library/{fname}"})
    catalog = {"version": "0.29.0", "count": len(assets), "categories": list(dict.fromkeys(a["category"] for a in assets)), "assets": assets}
    cat_path.write_text(json.dumps(catalog, ensure_ascii=False, indent=2), encoding="utf-8")
    return catalog

def list_glb_library(library_dir: Path | str) -> dict:
    """Fast catalog reader; automatically builds the default 10-asset library if missing."""
    root, cat_path = Path(library_dir), Path(library_dir) / "catalog.json"
    if cat_path.is_file():
        try:
            data = json.loads(cat_path.read_text("utf-8"))
            if len(data.get("assets") or []) >= len(DEFAULT_GLB_SPECS) and all((root / a["filename"]).is_file() for a in data["assets"]):
                return data
        except Exception: pass
    return ensure_default_glb_library(root, force=False)

def image_to_3d_relief_glb(rgba_image_path: Path | str, out_glb_path: Path | str, *, grid: int = 64, thickness: float = 0.28, metallic: float = 0.28, roughness: float = 0.26) -> dict:
    """Inflate any RGBA PNG into a smooth 360° rotatable 3D relief .glb with embedded texture."""
    img = Image.open(rgba_image_path).convert("RGBA")
    aspect, tex = max(1, img.width) / max(1, img.height), img.copy()
    if max(img.size) > 512: tex.thumbnail((512, 512), Image.Resampling.LANCZOS)
    buf = io.BytesIO(); tex.save(buf, format="PNG", optimize=True); png_bytes = buf.getvalue()
    g = max(8, int(grid))
    cols, rows = (g, max(8, round(g / aspect))) if aspect >= 1.0 else (max(8, round(g * aspect)), g)
    span_x, span_y = (1.6, 1.6 / aspect) if aspect >= 1.0 else (1.6 * aspect, 1.6)
    alpha = img.getchannel("A").resize((cols + 1, rows + 1), Image.Resampling.BILINEAR)
    raw_a = list(alpha.getdata())
    has_content = any(v > 12 for v in raw_a)
    has_trans = has_content and any(v < 245 for v in raw_a)
    padded = Image.new("L", (cols + 3, rows + 3), 0)
    padded.paste(alpha if has_content else Image.new("L", (cols + 1, rows + 1), 255), (1, 1))
    blurs = [list(padded.filter(ImageFilter.GaussianBlur(max(r0, g * f))).crop((1, 1, cols + 2, rows + 2)).getdata()) for r0, f in ((1.0, 0.03), (2.0, 0.08), (4.0, 0.16))]
    half_t, stride, depth = max(0.02, float(thickness)) * 0.5, cols + 1, [0.0] * ((rows + 1) * (cols + 1))
    for iy in range(1, rows):
        for ix in range(1, cols):
            k = iy * stride + ix; av = (raw_a[k] / 255.0) if has_content else 1.0
            if av >= 0.05: depth[k] = half_t * (max(0.0, (0.45 * blurs[0][k] + 0.35 * blurs[1][k] + 0.20 * blurs[2][k]) / 255.0) ** 0.65) * min(1.0, av * 2.5)
    pts, uvs, idx, f_id, b_id = [], [], [], {}, {}
    def get_v(ix: int, iy: int, side: int) -> int:
        k = iy * stride + ix; z = depth[k]; s = 0 if z <= 1e-6 else side; tbl = f_id if s >= 0 else b_id
        if k in tbl: return tbl[k]
        u, v = ix / cols, iy / rows; vid = len(pts); tbl[k] = vid
        pts.append(((u - 0.5) * span_x, (0.5 - v) * span_y, z if s >= 0 else -z)); uvs.append((u, v))
        if s == 0: b_id[k] = vid
        return vid
    for iy in range(rows):
        for ix in range(cols):
            if has_trans and all(raw_a[c] < 16 for c in (iy * stride + ix, iy * stride + ix + 1, (iy + 1) * stride + ix, (iy + 1) * stride + ix + 1)): continue
            f00, f10, f01, f11 = get_v(ix, iy, 1), get_v(ix + 1, iy, 1), get_v(ix, iy + 1, 1), get_v(ix + 1, iy + 1, 1)
            b00, b10, b01, b11 = get_v(ix, iy, -1), get_v(ix + 1, iy, -1), get_v(ix, iy + 1, -1), get_v(ix + 1, iy + 1, -1)
            idx.extend((f00, f01, f11, f00, f11, f10, b00, b11, b01, b00, b10, b11))
    mat = {**_mat("ReliefTextureMat", (1.0, 1.0, 1.0, 1.0), float(metallic), float(roughness), alpha="MASK" if has_trans else "OPAQUE", double=True), "baseColorTexturePng": png_bytes, "alphaCutoff": 0.15}
    return write_glb([{"positions": pts, "normals": compute_smooth_normals(pts, idx), "uvs": uvs, "indices": idx, "material": mat}], out_glb_path, asset_name=Path(out_glb_path).stem)
