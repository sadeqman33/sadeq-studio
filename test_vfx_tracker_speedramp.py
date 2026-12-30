#!/usr/bin/env python3
"""End-to-end unit & integration tests for Sadeq Studio v0.29.0 vfx_tracker_speedramp.

Designed to run directly under system python3 (stdlib + PIL only) and verify:
  1. Pure-Python Bezier speed curve math & CSS matrix3d homography helper.
  2. Automatic .venv-asr worker bridge for planar tracking, overlay compositing, and DIS speed-ramping.
  3. Sub-3px tracking accuracy and >= 0.75 confidence on a synthetic 3D perspective checkerboard MP4.
  4. Valid BT.709 yuv420p playable MP4 outputs verified with ffprobe.
"""
from __future__ import annotations

import json
import math
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

import vfx_tracker_speedramp as vfx


def _find_bin(name: str) -> str:
    found = shutil.which(name)
    if found:
        return found
    for prefix in ("/opt/homebrew/bin", "/usr/local/bin", "/usr/bin"):
        cand = Path(prefix) / name
        if cand.is_file():
            return str(cand)
    raise RuntimeError(f"{name} binary not found")


def _ffprobe_video(mp4_path: Path) -> dict:
    proc = subprocess.run(
        [
            _find_bin("ffprobe"), "-v", "error",
            "-select_streams", "v:0",
            "-count_frames",
            "-show_entries", "stream=codec_name,width,height,pix_fmt,nb_read_frames,r_frame_rate,color_space,color_primaries,color_transfer",
            "-show_entries", "format=duration,size",
            "-of", "json",
            str(mp4_path),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(proc.stdout)


def _solve_linear_8x8(A: list[list[float]], b: list[float]) -> list[float]:
    n = len(b)
    M = [row[:] + [b[i]] for i, row in enumerate(A)]
    for col in range(n):
        piv = max(range(col, n), key=lambda r: abs(M[r][col]))
        M[col], M[piv] = M[piv], M[col]
        div = M[col][col]
        for j in range(col, n + 1):
            M[col][j] /= div
        for r in range(n):
            if r != col:
                fac = M[r][col]
                for j in range(col, n + 1):
                    M[r][j] -= fac * M[col][j]
    return [M[i][n] for i in range(n)]


def _perspective_coeffs(dst_quad: list[list[float]], src_w: int, src_h: int) -> tuple[float, ...]:
    src_pts = [(0.0, 0.0), (float(src_w), 0.0), (float(src_w), float(src_h)), (0.0, float(src_h))]
    A: list[list[float]] = []
    b: list[float] = []
    for (dx, dy), (sx, sy) in zip(dst_quad, src_pts):
        A.append([dx, dy, 1.0, 0.0, 0.0, 0.0, -sx * dx, -sx * dy])
        b.append(sx)
        A.append([0.0, 0.0, 0.0, dx, dy, 1.0, -sy * dx, -sy * dy])
        b.append(sy)
    return tuple(_solve_linear_8x8(A, b))


def _make_checkerboard_texture(size: int = 256, tiles: int = 8) -> Image.Image:
    img = Image.new("RGB", (size, size), (240, 240, 240))
    draw = ImageDraw.Draw(img)
    step = size // tiles
    for r in range(tiles):
        for c in range(tiles):
            color = (22, 24, 30) if (r + c) % 2 == 0 else (238, 234, 224)
            draw.rectangle([c * step, r * step, (c + 1) * step - 1, (r + 1) * step - 1], fill=color)
    draw.rectangle([0, 0, size - 1, size - 1], outline=(220, 175, 70), width=4)
    return img


def _render_moving_checkerboard_mp4(out_mp4: Path, width: int = 384, height: int = 288, frames: int = 30, fps: int = 30) -> list[list[list[float]]]:
    tex = _make_checkerboard_texture(256, 8)
    mask_tex = Image.new("L", (256, 256), 255)
    gt_corners: list[list[list[float]]] = []

    cmd = [
        _find_bin("ffmpeg"), "-y", "-hide_banner", "-loglevel", "error",
        "-f", "rawvideo", "-pix_fmt", "rgb24",
        "-s", f"{width}x{height}", "-r", str(fps), "-i", "-",
        "-c:v", "libx264", "-preset", "fast", "-crf", "14",
        "-pix_fmt", "yuv420p", str(out_mp4),
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    assert proc.stdin is not None
    try:
        for i in range(frames):
            u = i / max(1, frames - 1)
            cx = 168.0 + 42.0 * u + 10.0 * math.sin(u * math.pi)
            cy = 138.0 + 14.0 * math.sin(u * math.pi * 1.2)
            half_w = 78.0 + 12.0 * u
            half_h = 68.0 + 9.0 * u
            tilt = 14.0 * u  # true perspective trapezoid foreshortening
            shear = 8.0 * math.sin(u * math.pi)
            quad = [
                [cx - half_w + tilt, cy - half_h + shear * 0.4],
                [cx + half_w - tilt * 0.7, cy - half_h - shear * 0.5],
                [cx + half_w + tilt * 0.5, cy + half_h + shear * 0.3],
                [cx - half_w - tilt * 0.4, cy + half_h - shear * 0.2],
            ]
            gt_corners.append(quad)
            coeffs = _perspective_coeffs(quad, 256, 256)
            warped = tex.transform((width, height), Image.Transform.PERSPECTIVE, coeffs, resample=Image.Resampling.BICUBIC)
            wmask = mask_tex.transform((width, height), Image.Transform.PERSPECTIVE, coeffs, resample=Image.Resampling.BILINEAR)
            bg = Image.new("RGB", (width, height), (20, 25, 34))
            comp = Image.composite(warped, bg, wmask)
            proc.stdin.write(comp.tobytes())
    finally:
        proc.stdin.close()
        err = ""
        if proc.stderr:
            err = proc.stderr.read().decode("utf-8", errors="replace")
            proc.stderr.close()
        rc = proc.wait()
        if rc != 0:
            raise RuntimeError(f"Synthetic checkerboard ffmpeg failed: {err}")
    return gt_corners


def _render_motion_clip_mp4(out_mp4: Path, width: int = 320, height: int = 180, frames: int = 60, fps: int = 30) -> None:
    cmd = [
        _find_bin("ffmpeg"), "-y", "-hide_banner", "-loglevel", "error",
        "-f", "rawvideo", "-pix_fmt", "rgb24",
        "-s", f"{width}x{height}", "-r", str(fps), "-i", "-",
        "-c:v", "libx264", "-preset", "fast", "-crf", "16",
        "-pix_fmt", "yuv420p", str(out_mp4),
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    assert proc.stdin is not None
    try:
        for i in range(frames):
            u = i / max(1, frames - 1)
            img = Image.new("RGB", (width, height), (18, 24, 38))
            draw = ImageDraw.Draw(img)
            # Moving parallax bars + bright tracking puck for strong DIS optical flow signal
            for k in range(5):
                x0 = int((k * 75 + u * 180) % (width + 40)) - 20
                draw.rectangle([x0, 12, x0 + 18, height - 12], fill=(38 + k * 14, 52 + k * 12, 82 + k * 10))
            px = int(32 + u * (width - 84))
            py = int(height * 0.5 + 34 * math.sin(u * math.pi * 2.0))
            draw.ellipse([px - 22, py - 22, px + 22, py + 22], fill=(242, 196, 92), outline=(255, 255, 255), width=3)
            draw.rectangle([px - 8, py - 8, px + 8, py + 8], fill=(26, 32, 48))
            proc.stdin.write(img.tobytes())
    finally:
        proc.stdin.close()
        err = ""
        if proc.stderr:
            err = proc.stderr.read().decode("utf-8", errors="replace")
            proc.stderr.close()
        rc = proc.wait()
        if rc != 0:
            raise RuntimeError(f"Synthetic motion clip ffmpeg failed: {err}")


def _make_rgba_overlay_png(out_png: Path, size: int = 160) -> None:
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle([10, 10, size - 10, size - 10], radius=18, fill=(22, 138, 214, 215), outline=(245, 210, 110, 255), width=6)
    draw.ellipse([size // 2 - 28, size // 2 - 28, size // 2 + 28, size // 2 + 28], fill=(255, 245, 220, 240))
    img.save(out_png)


class TestVfxTrackerAndSpeedRamp(unittest.TestCase):
    def test_pure_python_bezier_speed_curve_and_homography_matrix3d(self) -> None:
        # 1. Identity homography -> exact CSS identity matrix3d
        eye = [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]
        css_eye = vfx.homography_to_css_matrix3d(eye, 1920.0, 1080.0)
        self.assertEqual(css_eye, "matrix3d(1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1)")

        # Projective + translation homography check (column-major placement)
        H_proj = [[1.2, 0.1, 45.0], [-0.05, 0.9, 22.0], [0.0002, -0.0001, 1.0]]
        css_proj = vfx.homography_to_css_matrix3d(H_proj, 1920.0, 1080.0)
        self.assertTrue(css_proj.startswith("matrix3d(") and css_proj.endswith(")"))
        vals = [float(x.strip()) for x in css_proj[len("matrix3d("):-1].split(",")]
        self.assertEqual(len(vals), 16)
        self.assertAlmostEqual(vals[0], 1.2, places=6)
        self.assertAlmostEqual(vals[1], -0.05, places=6)
        self.assertAlmostEqual(vals[3], 0.0002, places=6)
        self.assertAlmostEqual(vals[12], 45.0, places=6)
        self.assertAlmostEqual(vals[13], 22.0, places=6)
        self.assertAlmostEqual(vals[15], 1.0, places=6)

        # 2. Pure-Python Bezier speed curve monotonicity & min/max speed bounds
        keyframes = [
            {"t": 0.0, "speed": 1.0},
            {"t": 0.35, "speed": 4.0},
            {"t": 0.70, "speed": 0.4},
            {"t": 1.0, "speed": 1.0},
        ]
        curve = vfx.evaluate_bezier_speed_curve(keyframes, out_duration_sec=2.0, out_fps=60.0)
        self.assertEqual(len(curve), 120)
        self.assertAlmostEqual(curve[0]["src_time_sec"], 0.0, places=6)
        for prev, curr in zip(curve, curve[1:]):
            self.assertGreater(curr["src_time_sec"], prev["src_time_sec"])
            self.assertGreater(curr["out_time_sec"], prev["out_time_sec"])
        speeds = [c["instant_speed"] for c in curve]
        self.assertAlmostEqual(min(speeds), 0.4, delta=0.02)
        self.assertAlmostEqual(max(speeds), 4.0, delta=0.02)

        # Seconds-based keyframes check
        sec_kf = [{"t": 0.0, "speed": 1.0}, {"t": 1.0, "speed": 2.5}, {"t": 2.0, "speed": 0.5}]
        curve_sec = vfx.evaluate_bezier_speed_curve(sec_kf, out_duration_sec=2.0, out_fps=30.0)
        self.assertEqual(len(curve_sec), 60)
        self.assertAlmostEqual(max(c["instant_speed"] for c in curve_sec), 2.5, delta=0.05)

    def test_planar_surface_tracking_and_overlay_end_to_end(self) -> None:
        with tempfile.TemporaryDirectory(prefix="vfx_planar_") as td:
            tmp = Path(td)
            src_mp4 = tmp / "checker_motion.mp4"
            overlay_png = tmp / "card_overlay.png"
            out_mp4 = tmp / "tracked_overlay.mp4"

            gt_corners = _render_moving_checkerboard_mp4(src_mp4, width=384, height=288, frames=30, fps=30)
            _make_rgba_overlay_png(overlay_png, size=160)

            # Track from anchor_frame=0 (via automatic .venv-asr bridge when run under system python3)
            res = vfx.track_planar_surface(src_mp4, gt_corners[0], anchor_frame=0, smooth_window=5)
            self.assertTrue(res["ok"])
            self.assertEqual(res["frame_count"], 30)
            self.assertEqual(len(res["tracked_frames"]), 30)
            self.assertGreaterEqual(res["mean_confidence"], 0.75)

            # Verify anchor frame has exact identity CSS matrix3d
            self.assertEqual(
                res["tracked_frames"][0]["css_matrix3d"],
                "matrix3d(1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1)",
            )

            # Measure exact Euclidean corner tracking error against ground truth across all frames
            errors: list[float] = []
            for frame_res, gt_q in zip(res["tracked_frames"], gt_corners):
                pred_q = frame_res["corners"]
                for (px, py), (gx, gy) in zip(pred_q, gt_q):
                    errors.append(math.hypot(px - gx, py - gy))
            mean_err = sum(errors) / len(errors)
            self.assertLess(mean_err, 3.0, f"Mean corner tracking error too high: {mean_err:.3f}px")

            # Also verify bidirectional tracking from a middle anchor frame (anchor_frame=15)
            mid_res = vfx.track_planar_surface(src_mp4, gt_corners[15], anchor_frame=15, smooth_window=5)
            self.assertTrue(mid_res["ok"])
            self.assertGreaterEqual(mid_res["mean_confidence"], 0.75)
            mid_errors = [
                math.hypot(px - gx, py - gy)
                for fr, gt_q in zip(mid_res["tracked_frames"], gt_corners)
                for (px, py), (gx, gy) in zip(fr["corners"], gt_q)
            ]
            self.assertLess(sum(mid_errors) / len(mid_errors), 3.0)

            # End-to-end RGBA overlay render onto tracked plane
            ov_res = vfx.render_tracked_planar_overlay(
                src_mp4, overlay_png, out_mp4, gt_corners[0], anchor_frame=0, opacity=0.92,
            )
            self.assertTrue(ov_res["ok"])
            self.assertTrue(out_mp4.is_file() and out_mp4.stat().st_size > 4000)

            probe = _ffprobe_video(out_mp4)
            stream = probe["streams"][0]
            self.assertEqual(stream["codec_name"], "h264")
            self.assertEqual(stream["pix_fmt"], "yuv420p")
            self.assertEqual(stream["color_space"], "bt709")
            self.assertEqual(int(stream["nb_read_frames"]), 30)

    def test_optical_flow_speedramp_end_to_end(self) -> None:
        with tempfile.TemporaryDirectory(prefix="vfx_ramp_") as td:
            tmp = Path(td)
            src_mp4 = tmp / "motion_src.mp4"
            out_mp4 = tmp / "speedramp_out.mp4"

            _render_motion_clip_mp4(src_mp4, width=320, height=180, frames=60, fps=30)

            keyframes = [
                {"t": 0.0, "speed": 1.0},
                {"t": 0.35, "speed": 3.5},
                {"t": 0.70, "speed": 0.4},
                {"t": 1.0, "speed": 1.0},
            ]
            res = vfx.render_optical_flow_speedramp(
                src_mp4, out_mp4, keyframes, out_duration_sec=1.5, out_fps=60.0,
            )
            self.assertTrue(res["ok"])
            self.assertEqual(res["out_frames"], 90)
            self.assertEqual(res["out_fps"], 60.0)
            self.assertGreater(res["flow_interpolated_frames"], 0)
            self.assertLessEqual(res["min_speed"], 0.45)
            self.assertGreaterEqual(res["max_speed"], 3.45)
            self.assertTrue(out_mp4.is_file() and out_mp4.stat().st_size > 4000)

            probe = _ffprobe_video(out_mp4)
            stream = probe["streams"][0]
            self.assertEqual(stream["codec_name"], "h264")
            self.assertEqual(stream["pix_fmt"], "yuv420p")
            self.assertEqual(stream["color_space"], "bt709")
            self.assertEqual(int(stream["nb_read_frames"]), 90)

            # Also verify auto-duration mode (out_duration_sec=None)
            out_auto = tmp / "speedramp_auto.mp4"
            res_auto = vfx.render_optical_flow_speedramp(
                src_mp4, out_auto, keyframes, out_duration_sec=None, out_fps=60.0,
            )
            self.assertTrue(res_auto["ok"])
            self.assertGreater(res_auto["out_frames"], 30)
            self.assertGreater(res_auto["flow_interpolated_frames"], 0)
            self.assertTrue(out_auto.is_file() and out_auto.stat().st_size > 4000)


if __name__ == "__main__":
    unittest.main()
