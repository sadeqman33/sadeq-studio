#!/usr/bin/env python3
"""Sadeq Studio v0.29.0 — 3D Planar Homography Tracker & Optical-Flow Bezier Speed-Ramp Engine.

Imports cleanly under system Python 3.13 (stdlib + PIL only; zero unguarded cv2/numpy imports).
Heavy CV ops automatically bridge to `.venv-asr/bin/python3 --worker <op>` via JSON stdin/stdout.
"""
from __future__ import annotations

import argparse
import contextlib
import json
import math
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Iterator

try:
    import cv2  # type: ignore
    import numpy as np  # type: ignore
except Exception:  # pragma: no cover - bridged to .venv-asr under system python3
    cv2 = np = None  # type: ignore

try:
    from scipy.signal import savgol_filter  # type: ignore
except Exception:  # pragma: no cover
    savgol_filter = None  # type: ignore

ROOT = Path(__file__).resolve().parent


def asr_python() -> Path:
    return ROOT / ".venv-asr" / "bin" / "python3"


def _ffmpeg_bin() -> str:
    found = shutil.which("ffmpeg") or next(
        (p for p in ("/opt/homebrew/bin/ffmpeg", "/usr/local/bin/ffmpeg", "/usr/bin/ffmpeg") if Path(p).is_file()), None
    )
    if not found:
        raise RuntimeError("ffmpeg binary not found")
    return found


def _run_asr_worker(op: str, payload: dict[str, Any]) -> dict[str, Any]:
    py = asr_python()
    if not py.is_file():
        raise RuntimeError(f"Missing .venv-asr Python runtime at {py}")
    proc = subprocess.run(
        [str(py), str(Path(__file__).resolve()), "--worker", op],
        input=json.dumps(payload), text=True, capture_output=True, check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"vfx_tracker_speedramp worker '{op}' failed (rc={proc.returncode}): {(proc.stderr or proc.stdout or '').strip()}")
    raw = (proc.stdout or "").strip()
    if not raw:
        raise RuntimeError(f"vfx_tracker_speedramp worker '{op}' returned empty stdout")
    return json.loads(raw.splitlines()[-1])


# --- Pure-Python Math Helpers (safe under both system python3 and .venv-asr) ---

def _fmt_css_num(val: float) -> str:
    if not math.isfinite(val):
        raise ValueError(f"Non-finite homography entry: {val}")
    if abs(val) < 1e-14:
        return "0"
    if abs(val - round(val)) < 1e-11:
        return str(int(round(val)))
    s = f"{val:.12f}".rstrip("0").rstrip(".")
    return "0" if s in ("", "-0") else s


def homography_to_css_matrix3d(H: list[list[float]], src_w: float = 1.0, src_h: float = 1.0) -> str:
    """Convert a 3x3 planar homography H into a column-major CSS matrix3d(...) string (transform-origin: 0 0)."""
    if len(H) != 3 or any(len(row) != 3 for row in H):
        raise ValueError("Homography H must be a 3x3 matrix")
    if src_w <= 0 or src_h <= 0:
        raise ValueError("src_w and src_h must be positive")
    m = [[float(H[r][c]) for c in range(3)] for r in range(3)]
    w_ctr = m[2][0] * (src_w * 0.5) + m[2][1] * (src_h * 0.5) + m[2][2]
    scale = m[2][2] if abs(m[2][2]) > 1e-12 else (w_ctr if abs(w_ctr) > 1e-12 else 1.0)
    scale = -scale if (scale < 0.0 and w_ctr < 0.0) else scale
    m = [[m[r][c] / scale for c in range(3)] for r in range(3)]
    entries = [
        m[0][0], m[1][0], 0.0, m[2][0], m[0][1], m[1][1], 0.0, m[2][1],
        0.0, 0.0, 1.0, 0.0, m[0][2], m[1][2], 0.0, m[2][2],
    ]
    return f"matrix3d({', '.join(_fmt_css_num(v) for v in entries)})"


def _parse_speed_knots(keyframes: list[dict[str, Any]], out_duration_sec: float | None) -> tuple[list[tuple[float, float]], bool]:
    if not keyframes:
        raise ValueError("keyframes must contain at least one speed knot")
    raw = sorted([(float(k["t"]), max(0.05, float(k["speed"]))) for k in keyframes], key=lambda kv: kv[0])
    if raw[0][0] < -1e-9:
        raise ValueError("Keyframe times must be non-negative")
    max_t = raw[-1][0]
    is_norm = max_t <= 1.0 + 1e-6 and (out_duration_sec is None or abs(max_t - 1.0) <= 1e-5 or abs(max_t - out_duration_sec) > 1e-4)
    if out_duration_sec is None:
        return raw, is_norm
    if out_duration_sec <= 0:
        raise ValueError("out_duration_sec must be positive")
    scale = float(out_duration_sec) if is_norm else 1.0
    knots: list[tuple[float, float]] = []
    for t_val, spd in raw:
        t_sec = t_val * scale
        if knots and abs(t_sec - knots[-1][0]) < 1e-9:
            knots[-1] = (t_sec, spd)
        else:
            knots.append((t_sec, spd))
    return knots, is_norm


def _eval_speed_and_integral(knots: list[tuple[float, float]], t: float) -> tuple[float, float]:
    """Evaluate C1-smooth cubic ease speed s(t) and exact analytical integral ∫_0^t s(τ) dτ."""
    if len(knots) == 1 or t <= knots[0][0]:
        return knots[0][1], knots[0][1] * max(0.0, t)
    integral = knots[0][1] * knots[0][0]
    for (t0, s0), (t1, s1) in zip(knots, knots[1:]):
        dt = t1 - t0
        if dt <= 1e-12:
            continue
        if t >= t1:
            integral += dt * 0.5 * (s0 + s1)
            continue
        u = (t - t0) / dt
        u2, u3 = u * u, u * u * u
        return s0 + (s1 - s0) * (3.0 * u2 - 2.0 * u3), integral + dt * (s0 * u + (s1 - s0) * (u3 - 0.5 * u3 * u))
    t_last, s_last = knots[-1]
    return s_last, integral + s_last * max(0.0, t - t_last)


def evaluate_bezier_speed_curve(keyframes: list[dict[str, Any]], out_duration_sec: float, out_fps: float = 60.0) -> list[dict[str, Any]]:
    """Interpolate C1-smooth cubic ease speed knots and integrate monotonic source timestamps per output frame."""
    if out_fps <= 0:
        raise ValueError("out_fps must be positive")
    knots, _ = _parse_speed_knots(keyframes, out_duration_sec)
    n_frames = max(1, int(round(float(out_duration_sec) * float(out_fps))))
    out: list[dict[str, Any]] = []
    for i in range(n_frames):
        t_out = i / float(out_fps)
        spd, t_src = _eval_speed_and_integral(knots, t_out)
        out.append({"frame": i, "out_time_sec": round(t_out, 6), "src_time_sec": round(t_src, 6), "instant_speed": round(spd, 6)})
    return out


# --- Video I/O & BT.709 H.264 Encoding Helpers (.venv-asr worker side) ---

def _read_video_frames(video_path: Path, max_frames: int | None = None) -> tuple[list[Any], list[Any], int, int, float]:
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        raise RuntimeError(f"Failed to open video: {video_path}")
    raw_fps = float(cap.get(cv2.CAP_PROP_FPS) or 30.0)
    fps = raw_fps if (math.isfinite(raw_fps) and raw_fps > 0.0) else 30.0
    bgrs, grays = [], []
    try:
        while max_frames is None or len(bgrs) < max_frames:
            ok, frame = cap.read()
            if not ok or frame is None:
                break
            bgrs.append(frame)
            grays.append(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY))
    finally:
        cap.release()
    if not bgrs:
        raise RuntimeError(f"No readable frames in video: {video_path}")
    h, w = bgrs[0].shape[:2]
    return bgrs, grays, int(w), int(h), fps


@contextlib.contextmanager
def _ffmpeg_writer(out_mp4: Path, width: int, height: int, fps: float) -> Iterator[Any]:
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    cmd = [_ffmpeg_bin(), "-y", "-hide_banner", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "bgr24",
           "-s", f"{width}x{height}", "-r", f"{fps:.6f}", "-i", "-"]
    if width % 2 or height % 2:
        cmd += ["-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2"]
    cmd += ["-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p",
            "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-movflags", "+faststart", str(out_mp4)]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    assert proc.stdin is not None
    try:
        yield proc.stdin
    finally:
        proc.stdin.close()
        err = proc.stderr.read().decode("utf-8", errors="replace") if proc.stderr else ""
        if proc.stderr:
            proc.stderr.close()
        if proc.wait() != 0:
            raise RuntimeError(f"ffmpeg encoding failed: {err.strip()}")


# --- 1. True 3D Planar / Perspective Homography Camera Tracker ---

def _quad_signed_area(pts: Any) -> float:
    return 0.5 * float(np.sum(pts[:, 0] * np.roll(pts[:, 1], -1) - np.roll(pts[:, 0], -1) * pts[:, 1]))


def _is_valid_quad(corners: Any, ref_area: float) -> bool:
    if not np.all(np.isfinite(corners)):
        return False
    area = _quad_signed_area(corners)
    if ref_area * area <= 0.0 or not (0.04 <= abs(area) / max(abs(ref_area), 1.0) <= 25.0):
        return False
    signs = [
        float((corners[(i + 1) % 4][0] - corners[i][0]) * (corners[(i + 2) % 4][1] - corners[(i + 1) % 4][1])
              - (corners[(i + 1) % 4][1] - corners[i][1]) * (corners[(i + 2) % 4][0] - corners[(i + 1) % 4][0]))
        for i in range(4)
    ]
    return all(s > 0 for s in signs) or all(s < 0 for s in signs)


def _detect_quad_features(gray: Any, corners: Any, max_corners: int = 300) -> Any:
    mask = np.zeros(gray.shape[:2], dtype=np.uint8)
    cv2.fillPoly(mask, [np.round(corners).astype(np.int32).reshape(-1, 1, 2)], 255)
    pts = cv2.goodFeaturesToTrack(gray, maxCorners=max_corners, qualityLevel=0.01, minDistance=6, mask=mask, blockSize=7)
    if pts is None or len(pts) < 16:
        pts = cv2.goodFeaturesToTrack(gray, maxCorners=max_corners, qualityLevel=0.002, minDistance=5, mask=mask, blockSize=5)
    if pts is None or len(pts) == 0:
        return np.empty((0, 1, 2), dtype=np.float32)
    return cv2.cornerSubPix(gray, pts.astype(np.float32), (5, 5), (-1, -1), (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 25, 0.01))


def _track_direction(grays: list[Any], anchor_idx: int, step_indices: list[int], anchor_quad: Any, init_pts: Any, results: dict[int, tuple[Any, Any, float, float]]) -> None:
    if not step_indices or len(init_pts) < 4:
        return
    h, w, ref_area = grays[0].shape[0], grays[0].shape[1], _quad_signed_area(anchor_quad)
    lk = dict(winSize=(21, 21), maxLevel=4, criteria=(cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 30, 0.01))
    prev_idx, H_curr, curr_quad = anchor_idx, np.eye(3, dtype=np.float64), anchor_quad.copy()
    curr_pts, anchor_pts, target_pool = init_pts.astype(np.float32).copy(), init_pts.astype(np.float32).copy(), max(32, len(init_pts))
    for idx in step_indices:
        prev_g, curr_g = grays[prev_idx], grays[idx]
        if len(curr_pts) < 4:
            results[idx], prev_idx = (curr_quad.copy(), H_curr.copy(), 0.0, 0.0), idx
            continue
        p1, st_f, _ = cv2.calcOpticalFlowPyrLK(prev_g, curr_g, curr_pts, None, **lk)
        p0_b, st_b, _ = cv2.calcOpticalFlowPyrLK(curr_g, prev_g, p1, None, **lk)
        fb_err = np.linalg.norm(curr_pts - p0_b, axis=2).reshape(-1)
        valid = ((st_f.reshape(-1) == 1) & (st_b.reshape(-1) == 1) & (fb_err < 1.25)
                 & (p1[:, 0, 0] >= 0) & (p1[:, 0, 0] < w) & (p1[:, 0, 1] >= 0) & (p1[:, 0, 1] < h))
        p1_good, a_good, inlier_ratio, conf = p1[valid], anchor_pts[valid], 0.0, 0.0
        if len(p1_good) >= 4:
            H_cand, mask = cv2.findHomography(a_good.reshape(-1, 1, 2), p1_good.reshape(-1, 1, 2), cv2.RANSAC, 3.0)
            if H_cand is not None and mask is not None and abs(float(H_cand[2, 2])) > 1e-8:
                H_cand /= float(H_cand[2, 2])
                cand_quad = cv2.perspectiveTransform(anchor_quad.reshape(-1, 1, 2), H_cand).reshape(-1, 2)
                in_m = mask.reshape(-1).astype(bool)
                n_in = int(in_m.sum())
                if n_in >= 4 and _is_valid_quad(cand_quad, ref_area):
                    H_curr, curr_quad, inlier_ratio = H_cand, cand_quad, n_in / float(len(p1_good))
                    conf = float(np.clip(inlier_ratio * (0.5 + 0.5 * min(1.0, n_in / 12.0)), 0.0, 1.0))
                    curr_pts, anchor_pts = p1_good[in_m], a_good[in_m]
                else:
                    curr_pts, anchor_pts = p1_good, a_good
        if len(curr_pts) < max(24, int(0.45 * target_pool)):
            fresh = _detect_quad_features(curr_g, curr_quad, max_corners=300)
            if len(fresh) > 0:
                try:
                    H_inv = np.linalg.inv(H_curr)
                    if len(curr_pts) > 0:
                        ex = curr_pts.reshape(-1, 2)
                        fresh = fresh[[k for k, pt in enumerate(fresh.reshape(-1, 2)) if float(np.min(np.linalg.norm(ex - pt, axis=1))) >= 6.0]]
                    if len(fresh) > 0:
                        fresh_a = cv2.perspectiveTransform(fresh.astype(np.float64), H_inv).astype(np.float32)
                        curr_pts, anchor_pts = np.concatenate([curr_pts, fresh], axis=0)[:300], np.concatenate([anchor_pts, fresh_a], axis=0)[:300]
                except np.linalg.LinAlgError:
                    pass
        results[idx], prev_idx = (curr_quad.copy(), H_curr.copy(), inlier_ratio, conf), idx


def _smooth_corner_trajectories(corners_seq: Any, smooth_window: int, anchor_frame: int) -> Any:
    n = len(corners_seq)
    win = min(smooth_window | 1, n if n % 2 == 1 else n - 1)
    if smooth_window < 3 or win < 3:
        return corners_seq
    out = corners_seq.copy()
    for c in range(4):
        for ax in range(2):
            if savgol_filter is not None:
                out[:, c, ax] = savgol_filter(corners_seq[:, c, ax], window_length=win, polyorder=min(2, win - 1))
            else:
                half = win // 2
                w_k = np.array([half + 1 - abs(k) for k in range(-half, half + 1)], dtype=np.float64)
                out[:, c, ax] = np.convolve(np.pad(corners_seq[:, c, ax], (half, half), mode="edge"), w_k / w_k.sum(), mode="valid")
    out[anchor_frame] = corners_seq[anchor_frame]
    return out


def track_planar_surface(video_path: str | Path, quad: list[list[float]] | None = None, *, anchor_frame: int = 0, max_frames: int | None = None, smooth_window: int = 5) -> dict[str, Any]:
    """Track a planar surface quad via PyrLK + FB-error rejection + RANSAC homography + Savitzky-Golay smoothing."""
    if cv2 is None or np is None:
        return _run_asr_worker("track_planar_surface", {
            "video_path": str(Path(video_path)), "quad": quad, "anchor_frame": int(anchor_frame),
            "max_frames": None if max_frames is None else int(max_frames), "smooth_window": int(smooth_window),
        })
    _, grays, w, h, fps = _read_video_frames(Path(video_path), max_frames=max_frames)
    n, a_idx = len(grays), max(0, min(int(anchor_frame), len(grays) - 1))
    if quad is None:
        a_quad = np.array([[0.2 * w, 0.2 * h], [0.8 * w, 0.2 * h], [0.8 * w, 0.8 * h], [0.2 * w, 0.8 * h]], dtype=np.float64)
    else:
        if len(quad) != 4:
            raise ValueError("quad must contain exactly 4 [x, y] corner points")
        a_quad = np.array([[float(p[0]), float(p[1])] for p in quad], dtype=np.float64)
    init_pts = _detect_quad_features(grays[a_idx], a_quad, max_corners=300)
    raw: dict[int, tuple[Any, Any, float, float]] = {a_idx: (a_quad.copy(), np.eye(3, dtype=np.float64), 1.0, 1.0)}
    _track_direction(grays, a_idx, list(range(a_idx + 1, n)), a_quad, init_pts, raw)
    _track_direction(grays, a_idx, list(range(a_idx - 1, -1, -1)), a_quad, init_pts, raw)
    smoothed = _smooth_corner_trajectories(np.stack([raw[i][0] for i in range(n)], axis=0), int(smooth_window), a_idx)
    tracked_frames, confs, src_q32 = [], [], a_quad.astype(np.float32)
    for i in range(n):
        _, _, inlier_r, conf = raw[i]
        c_pts = smoothed[i]
        H_mat = np.eye(3, dtype=np.float64) if i == a_idx else cv2.getPerspectiveTransform(src_q32, c_pts.astype(np.float32)).astype(np.float64)
        if abs(float(H_mat[2, 2])) > 1e-12:
            H_mat /= float(H_mat[2, 2])
        H_list = [[round(float(H_mat[r, c]), 8) for c in range(3)] for r in range(3)]
        tracked_frames.append({
            "frame": i, "time_sec": round(i / fps, 6),
            "corners": [[round(float(p[0]), 4), round(float(p[1]), 4)] for p in c_pts],
            "H": H_list, "css_matrix3d": homography_to_css_matrix3d(H_list, float(w), float(h)),
            "inlier_ratio": round(float(inlier_r), 4), "confidence": round(float(conf), 4),
        })
        confs.append(float(conf))
    return {
        "ok": True, "width": w, "height": h, "fps": round(fps, 6), "frame_count": n,
        "anchor_frame": a_idx, "tracked_frames": tracked_frames,
        "mean_confidence": round(float(sum(confs) / max(1, len(confs))), 4),
    }


def render_tracked_planar_overlay(video_path: str | Path, overlay_rgba_path: str | Path, out_mp4: str | Path, quad: list[list[float]], *, anchor_frame: int = 0, opacity: float = 1.0) -> dict[str, Any]:
    """Track a planar surface and warp-composite a premultiplied RGBA overlay into a BT.709 MP4."""
    if cv2 is None or np is None:
        return _run_asr_worker("render_tracked_planar_overlay", {
            "video_path": str(Path(video_path)), "overlay_rgba_path": str(Path(overlay_rgba_path)),
            "out_mp4": str(Path(out_mp4)), "quad": quad, "anchor_frame": int(anchor_frame), "opacity": float(opacity),
        })
    track = track_planar_surface(video_path, quad, anchor_frame=anchor_frame)
    bgrs, _, w, h, fps = _read_video_frames(Path(video_path))
    img = cv2.imread(str(overlay_rgba_path), cv2.IMREAD_UNCHANGED)
    if img is None:
        raise RuntimeError(f"Failed to read overlay image: {overlay_rgba_path}")
    img = cv2.cvtColor(img, cv2.COLOR_GRAY2BGRA) if img.ndim == 2 else (cv2.cvtColor(img, cv2.COLOR_BGR2BGRA) if img.shape[2] == 3 else img)
    a_src = (img[:, :, 3:4].astype(np.float32) / 255.0) * float(np.clip(opacity, 0.0, 1.0))
    premul_ov = np.concatenate([img[:, :, :3].astype(np.float32) * a_src, a_src], axis=2)
    oh, ow = premul_ov.shape[:2]
    src_rect = np.array([[0, 0], [ow - 1, 0], [ow - 1, oh - 1], [0, oh - 1]], dtype=np.float32)
    corners = [np.array(tf["corners"], dtype=np.float32) for tf in track["tracked_frames"]]
    n, out_path = min(len(bgrs), len(corners)), Path(out_mp4)
    with _ffmpeg_writer(out_path, w, h, fps) as pipe:
        for i in range(n):
            c_cur, c_prev, c_next = corners[i], corners[max(0, i - 1)], corners[min(n - 1, i + 1)]
            vel = float(np.mean(np.linalg.norm(c_next - c_prev, axis=1))) * 0.5
            if vel > 2.0:
                warped = np.zeros((h, w, 4), dtype=np.float32)
                for off, wt in ((-0.22, 0.22), (0.0, 0.56), (0.22, 0.22)):
                    H_ov = cv2.getPerspectiveTransform(src_rect, (c_cur + off * 0.5 * (c_next - c_prev)).astype(np.float32))
                    warped += wt * cv2.warpPerspective(premul_ov, H_ov, (w, h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT)
            else:
                warped = cv2.warpPerspective(premul_ov, cv2.getPerspectiveTransform(src_rect, c_cur), (w, h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT)
            alpha = np.clip(warped[:, :, 3:4], 0.0, 1.0)
            pipe.write(np.clip(warped[:, :, :3] + bgrs[i].astype(np.float32) * (1.0 - alpha), 0.0, 255.0).astype(np.uint8).tobytes())
    return {"ok": True, "out_mp4": str(out_path), "width": w, "height": h, "fps": round(fps, 6), "frame_count": n, "mean_confidence": track["mean_confidence"]}


# --- 2. Smooth Optical-Flow Bezier Speed-Ramp Engine ---

def _sample_linear_frame(frames_bgr: list[Any], f_idx: float) -> Any:
    n = len(frames_bgr)
    clamped = min(max(f_idx, 0.0), float(n - 1))
    i0 = min(int(math.floor(clamped)), max(0, n - 2))
    i1, alpha = min(i0 + 1, n - 1), clamped - i0
    if i0 == i1 or alpha <= 1e-4:
        return frames_bgr[i0].astype(np.float32)
    return frames_bgr[i1].astype(np.float32) if alpha >= 1.0 - 1e-4 else (1.0 - alpha) * frames_bgr[i0].astype(np.float32) + alpha * frames_bgr[i1].astype(np.float32)


def render_optical_flow_speedramp(video_path: str | Path, out_mp4: str | Path, keyframes: list[dict[str, Any]], *, out_duration_sec: float | None = None, out_fps: float = 60.0) -> dict[str, Any]:
    """Render a C1-smooth Bezier speed ramp with bidirectional DIS optical-flow slow-mo & burst shutter blur."""
    if cv2 is None or np is None:
        return _run_asr_worker("render_optical_flow_speedramp", {
            "video_path": str(Path(video_path)), "out_mp4": str(Path(out_mp4)), "keyframes": keyframes,
            "out_duration_sec": None if out_duration_sec is None else float(out_duration_sec), "out_fps": float(out_fps),
        })
    bgrs, grays, w, h, src_fps = _read_video_frames(Path(video_path))
    n_src, max_src_sec = len(bgrs), max(0.0, (len(bgrs) - 1) / src_fps)
    if out_duration_sec is None:
        raw_knots, is_norm = _parse_speed_knots(keyframes, None)
        out_dur = max(0.2, max_src_sec / max(0.05, _eval_speed_and_integral(raw_knots, 1.0)[1])) if is_norm else max(0.2, raw_knots[-1][0])
    else:
        out_dur = float(out_duration_sec)
    curve = evaluate_bezier_speed_curve(keyframes, out_dur, out_fps=out_fps)
    end_src = curve[-1]["src_time_sec"] if curve else 0.0
    t_scale = (max_src_sec / end_src) if (end_src > max_src_sec and end_src > 1e-9) else 1.0
    dis = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_MEDIUM)
    grid_x, grid_y = np.meshgrid(np.arange(w, dtype=np.float32), np.arange(h, dtype=np.float32))
    flow_cache: dict[int, tuple[Any, Any]] = {}
    flow_interp, out_path = 0, Path(out_mp4)
    with _ffmpeg_writer(out_path, w, h, float(out_fps)) as pipe:
        for s in curve:
            spd = float(s["instant_speed"])
            f_idx = min(max(float(s["src_time_sec"]) * t_scale * src_fps, 0.0), float(n_src - 1))
            i0, alpha = min(int(math.floor(f_idx)), max(0, n_src - 2)), 0.0
            alpha = float(np.clip(f_idx - i0, 0.0, 1.0))
            if spd < 0.85 and n_src >= 2 and 0.005 < alpha < 0.995:
                if i0 not in flow_cache:
                    if len(flow_cache) >= 3:
                        flow_cache.pop(next(iter(flow_cache)))
                    flow_cache[i0] = (dis.calc(grays[i0], grays[i0 + 1], None), dis.calc(grays[i0 + 1], grays[i0], None))
                f_fwd, f_bwd = flow_cache[i0]
                w0 = cv2.remap(bgrs[i0], grid_x - alpha * f_fwd[:, :, 0], grid_y - alpha * f_fwd[:, :, 1], cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
                w1 = cv2.remap(bgrs[i0 + 1], grid_x - (1.0 - alpha) * f_bwd[:, :, 0], grid_y - (1.0 - alpha) * f_bwd[:, :, 1], cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
                frame = np.clip((1.0 - alpha) * w0.astype(np.float32) + alpha * w1.astype(np.float32), 0, 255).astype(np.uint8)
                flow_interp += 1
            elif spd > 1.8 and n_src >= 2:
                half_span = max(0.6, 0.25 * spd * (src_fps / float(out_fps)))
                acc = np.zeros((h, w, 3), dtype=np.float32)
                for off, wt in ((-1.0, 0.12), (-0.5, 0.22), (0.0, 0.32), (0.5, 0.22), (1.0, 0.12)):
                    acc += wt * _sample_linear_frame(bgrs, f_idx + off * half_span)
                frame = np.clip(acc, 0, 255).astype(np.uint8)
            else:
                frame = np.clip(_sample_linear_frame(bgrs, f_idx), 0, 255).astype(np.uint8)
            pipe.write(frame.tobytes())
    speeds = [float(s["instant_speed"]) for s in curve]
    return {
        "ok": True, "out_mp4": str(out_path), "out_frames": len(curve), "out_fps": float(out_fps),
        "out_duration_sec": round(len(curve) / float(out_fps), 6),
        "min_speed": round(min(speeds), 4), "max_speed": round(max(speeds), 4),
        "flow_interpolated_frames": int(flow_interp),
    }


def _worker_main() -> int:
    parser = argparse.ArgumentParser(description="vfx_tracker_speedramp .venv-asr worker")
    parser.add_argument("--worker", required=True, choices=["track_planar_surface", "render_tracked_planar_overlay", "render_optical_flow_speedramp"])
    payload = json.loads(sys.stdin.read() or "{}")
    dispatch = {"track_planar_surface": track_planar_surface, "render_tracked_planar_overlay": render_tracked_planar_overlay, "render_optical_flow_speedramp": render_optical_flow_speedramp}
    sys.stdout.write(json.dumps(dispatch[parser.parse_args().worker](**payload)) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(_worker_main())
