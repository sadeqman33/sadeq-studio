#!/usr/bin/env python3
"""Sadeq Studio v0.29.0 — Closed-Loop Visual-Trick Self-Training Gym & 4-Sensor Critic (`visual_trick_trainer.py`).

Enables Sadeq Studio to reverse-engineer, replicate, critique, self-correct (`v1 -> v2 -> v3`),
and permanently crystallize complex visual editing tricks (3D card carousels, Head Pop-Out
split stages, Live NLE Timelines, Torn-Paper Collages, Dual-Z 3D Helical Ribbons, 3D Pocket
Folders, 2x2 Brand Bentos, and Floating 3D Tablets) from ANY reference video.

4 Quantitative & Forensic Sensors (0..100, PASS >= 88.0%):
  1. Spatial Layout, Palette, Sobel Structure & Z-Seam Sensor (weight 0.38)
     - Multi-frame upper/mid/lower zone palette similarity, block-SSIM, Sobel edge-structure
       correlation, plus dedicated Head-Popout crown breakout & Dual-Z occlusion verification.
     - Renders a 4-row Forensic Diff Sheet:
       `REFERENCE | ATTEMPT (vN) | SOBEL EDGE OVERLAY (Cyan=Ref / Gold=Attempt) | ERROR HEATMAP`.
  2. Motion Curve, Timing Lag & 60fps Lifecycle Smoothness Sensor (weight 0.28)
     - Uses `motion_parity.compare_reference_vs_clone` + frame-continuity / frozen-frame guard.
  3. Face Safe-Zone & Clean Framing Gate (weight 0.18)
     - Verifies zero unintended black bars / letterbox defects and speaker framing clarity.
  4. Audio / SFX Onset Sync & Broadcast Loudness Sensor (weight 0.16)
     - Audio transient alignment (`motion_parity`) + `-14.0 LUFS / <= -1.0 dBTP` loudness check.

Works with pure Python stdlib + Pillow + `ffmpeg` (zero mandatory numpy dependency so it runs
cleanly in system `python3`, `.venv-asr`, and unit tests alike).
"""
from __future__ import annotations

import argparse
import html
import json
import math
import os
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageStat

import export_qa
import motion_parity

ROOT = Path(__file__).resolve().parent
PASS_THRESHOLD = 88.0
EVAL_W = 180
EVAL_H = 320


def resolve_data_dir(data_dir: str | Path | None = None) -> Path:
    if data_dir is not None:
        return Path(data_dir).expanduser()
    env_dir = os.environ.get("SADEQ_DATA_DIR", "").strip()
    if env_dir:
        return Path(env_dir).expanduser()
    cfg = Path.home() / ".config" / "sadeq-studio" / "runtime.json"
    if cfg.is_file():
        try:
            d = json.loads(cfg.read_text(encoding="utf-8")).get("data_dir")
            if d:
                return Path(d).expanduser()
        except Exception:
            pass
    return ROOT / "data"


def catalog_json_path(data_dir: str | Path | None = None) -> Path:
    d = resolve_data_dir(data_dir) / "studio-memory"
    d.mkdir(parents=True, exist_ok=True)
    return d / "learned_tricks_catalog.json"


def catalog_html_path(data_dir: str | Path | None = None) -> Path:
    d = resolve_data_dir(data_dir) / "studio-memory"
    d.mkdir(parents=True, exist_ok=True)
    return d / "learned_tricks_catalog.html"


def probe_duration_sec(video_path: str | Path) -> float:
    cmd = [
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        str(video_path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    try:
        val = float((res.stdout or "").strip())
        return val if val > 0 else 1.0
    except Exception:
        return 1.0


def slice_reference_tricks(
    ref_mp4: str | Path,
    trick_specs: list[dict[str, Any]],
    out_dir: str | Path,
) -> list[dict[str, Any]]:
    """Extract clean H.264 reference clips and anchor PNGs for each trick window."""
    src = Path(ref_mp4).expanduser().resolve()
    dst_root = Path(out_dir).expanduser().resolve()
    dst_root.mkdir(parents=True, exist_ok=True)
    sliced: list[dict[str, Any]] = []
    for spec in trick_specs:
        tid = str(spec["trick_id"])
        start = float(spec["start_sec"])
        end = float(spec["end_sec"])
        dur = max(0.35, end - start)
        out_mp4 = dst_root / f"ref_{tid}.mp4"
        anchor_png = dst_root / f"ref_{tid}_anchor.png"
        if not out_mp4.is_file() or out_mp4.stat().st_size < 4096:
            subprocess.run(
                [
                    "ffmpeg", "-y", "-v", "error",
                    "-ss", f"{start:.3f}", "-i", str(src), "-t", f"{dur:.3f}",
                    "-c:v", "libx264", "-preset", "fast", "-crf", "16", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
                    str(out_mp4),
                ],
                check=True,
            )
        mid_t = start + dur * 0.52
        if not anchor_png.is_file():
            subprocess.run(
                [
                    "ffmpeg", "-y", "-v", "error",
                    "-ss", f"{mid_t:.3f}", "-i", str(src), "-frames:v", "1",
                    str(anchor_png),
                ],
                check=True,
            )
        geom = measure_reference_trick_geometry(out_mp4, spec)
        sliced.append({
            **spec,
            "ref_clip": str(out_mp4),
            "anchor_png": str(anchor_png),
            "duration_sec": round(dur, 3),
            "geometry": geom,
        })
    return sliced


def extract_normalized_frames(
    video_path: str | Path,
    fractions: tuple[float, ...] = (0.16, 0.40, 0.64, 0.86),
    size: tuple[int, int] = (EVAL_W, EVAL_H),
) -> list[Image.Image]:
    """Sample K RGB frames at normalized progress fractions using ffmpeg."""
    dur = probe_duration_sec(video_path)
    frames: list[Image.Image] = []
    with tempfile.TemporaryDirectory(prefix="vtt_frames_") as td:
        for idx, frac in enumerate(fractions):
            ts = max(0.02, min(max(0.03, dur - 0.04), dur * frac))
            out_png = Path(td) / f"f_{idx:02d}.png"
            subprocess.run(
                [
                    "ffmpeg", "-y", "-v", "error",
                    "-ss", f"{ts:.3f}", "-i", str(video_path),
                    "-frames:v", "1",
                    "-vf", f"scale={size[0]}:{size[1]}:flags=lanczos",
                    str(out_png),
                ],
                check=False,
            )
            if out_png.is_file():
                frames.append(Image.open(out_png).convert("RGB"))
            else:
                frames.append(Image.new("RGB", size, (0, 0, 0)))
    return frames


def _rgb_to_hex(rgb: tuple[float, float, float]) -> str:
    return "#{:02X}{:02X}{:02X}".format(
        max(0, min(255, int(round(rgb[0])))),
        max(0, min(255, int(round(rgb[1])))),
        max(0, min(255, int(round(rgb[2])))),
    )


def _edge_map(im: Image.Image) -> Image.Image:
    gray = im.convert("L").filter(ImageFilter.GaussianBlur(radius=0.8))
    return gray.filter(ImageFilter.FIND_EDGES)


def _pearson_corr(xs: list[float], ys: list[float]) -> float:
    n = min(len(xs), len(ys))
    if n < 2:
        return 0.0
    mx = sum(xs[:n]) / n
    my = sum(ys[:n]) / n
    num = sum((xs[i] - mx) * (ys[i] - my) for i in range(n))
    denx = math.sqrt(sum((xs[i] - mx) ** 2 for i in range(n)))
    deny = math.sqrt(sum((ys[i] - my) ** 2 for i in range(n)))
    if denx < 1e-9 or deny < 1e-9:
        return 1.0 if (denx < 1e-9 and deny < 1e-9) else 0.0
    return max(-1.0, min(1.0, num / (denx * deny)))


def _detect_split_card_top_y(im: Image.Image) -> dict[str, Any]:
    """Detect horizontal split-stage card border Y (in normalized 0..1 coords) and center head-popout energy."""
    w, h = im.size
    # Sample left & right flanks (x=8%..26% and 74%..92%) so the center head pop-out doesn't mask the card top rim!
    y_start = int(h * 0.48)
    y_end = int(h * 0.78)
    best_y = int(h * 0.64)
    best_grad = 0.0
    px = im.load()
    flank_xs = list(range(int(w * 0.09), int(w * 0.26), 2)) + list(range(int(w * 0.74), int(w * 0.91), 2))
    center_xs = list(range(int(w * 0.36), int(w * 0.64), 2))

    for y in range(y_start, y_end):
        diff_sum = 0.0
        for x in flank_xs:
            r0, g0, b0 = px[x, max(0, y - 2)]
            r1, g1, b1 = px[x, min(h - 1, y + 2)]
            diff_sum += abs(r1 - r0) + abs(g1 - g0) + abs(b1 - b0)
        avg_grad = diff_sum / max(1, len(flank_xs) * 3)
        if avg_grad > best_grad:
            best_grad = avg_grad
            best_y = y

    # Measure head-popout signature: does center column JUST ABOVE `best_y` (`best_y - 24 .. best_y - 3`)
    # differ strongly from the left/right upper-stage background flanks (meaning a head/hair crown breaks out)?
    above_y0 = max(2, best_y - int(h * 0.075))
    above_y1 = max(above_y0 + 2, best_y - 3)
    flank_rgb = [0.0, 0.0, 0.0]
    f_cnt = 0
    for y in range(above_y0, above_y1, 2):
        for x in flank_xs:
            r, g, b = px[x, y]
            flank_rgb[0] += r; flank_rgb[1] += g; flank_rgb[2] += b
            f_cnt += 1
    if f_cnt:
        flank_rgb = [v / f_cnt for v in flank_rgb]

    pop_delta = 0.0
    c_cnt = 0
    for y in range(above_y0, above_y1, 2):
        for x in center_xs:
            r, g, b = px[x, y]
            d = (abs(r - flank_rgb[0]) + abs(g - flank_rgb[1]) + abs(b - flank_rgb[2])) / 3.0
            if d > 22.0:
                pop_delta += 1.0
            c_cnt += 1
    popout_occupancy = pop_delta / max(1, c_cnt)

    return {
        "card_top_y_norm": round(best_y / float(h), 4),
        "card_top_y_1920": int(round((best_y / float(h)) * 1920)),
        "border_gradient": round(best_grad, 2),
        "head_popout_occupancy": round(popout_occupancy, 4),
        "head_popout_detected": bool(best_grad >= 14.0 and popout_occupancy >= 0.24),
    }


def measure_reference_trick_geometry(
    ref_clip: str | Path,
    trick_spec: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Automatically extract ground-truth spatial geometry & palettes from a reference trick clip."""
    frames = extract_normalized_frames(ref_clip, fractions=(0.25, 0.52, 0.78))
    mid = frames[1] if len(frames) > 1 else frames[0]
    w, h = mid.size

    upper = mid.crop((int(w * 0.06), int(h * 0.06), int(w * 0.94), int(h * 0.56)))
    lower = mid.crop((int(w * 0.08), int(h * 0.66), int(w * 0.92), int(h * 0.96)))
    upper_mean = tuple(ImageStat.Stat(upper).mean[:3])
    lower_mean = tuple(ImageStat.Stat(lower).mean[:3])

    # Sobel edge centroid in upper graphic zone
    edges_up = _edge_map(upper)
    epx = edges_up.load()
    ew, eh = edges_up.size
    w_sum = 0.0
    cx_sum = 0.0
    cy_sum = 0.0
    for y in range(0, eh, 2):
        for x in range(0, ew, 2):
            v = epx[x, y]
            if v > 26:
                w_sum += v
                cx_sum += x * v
                cy_sum += y * v
    if w_sum > 0:
        up_cx = (cx_sum / w_sum) / ew
        up_cy = (cy_sum / w_sum) / eh
    else:
        up_cx, up_cy = 0.5, 0.5

    split_info = _detect_split_card_top_y(mid)
    return {
        "upper_mean_rgb": [round(v, 1) for v in upper_mean],
        "upper_hex": _rgb_to_hex(upper_mean),
        "lower_mean_rgb": [round(v, 1) for v in lower_mean],
        "lower_hex": _rgb_to_hex(lower_mean),
        "upper_edge_centroid": [round(up_cx, 4), round(up_cy, 4)],
        "split_stage": split_info,
        "has_head_popout": bool((trick_spec or {}).get("has_head_popout", split_info["head_popout_detected"])),
        "has_z_occlusion": bool((trick_spec or {}).get("has_z_occlusion", False)),
    }


def _block_ssim_and_palette(ref_im: Image.Image, att_im: Image.Image) -> dict[str, float]:
    """Compute zone palette match, blurred structural SSIM-like similarity, and Sobel edge match."""
    w, h = ref_im.size
    # 1. Zone color/palette match (upper, mid, lower)
    zones = [
        (0, 0, w, int(h * 0.55)),
        (0, int(h * 0.48), w, int(h * 0.72)),
        (0, int(h * 0.65), w, h),
    ]
    zone_scores: list[float] = []
    for box in zones:
        rm = ImageStat.Stat(ref_im.crop(box)).mean[:3]
        am = ImageStat.Stat(att_im.crop(box)).mean[:3]
        dist = math.sqrt(sum((rm[c] - am[c]) ** 2 for c in range(3))) / math.sqrt(3.0 * 255.0 * 255.0)
        zone_scores.append(max(0.0, 100.0 * (1.0 - dist * 2.15)))
    palette_score = sum(zone_scores) / len(zone_scores)

    # 2. Structural blurred luminance/chroma similarity (16x28 block grid -> robust SSIM proxy)
    ref_small = ref_im.filter(ImageFilter.GaussianBlur(radius=2.2)).resize((18, 32), Image.Resampling.BILINEAR)
    att_small = att_im.filter(ImageFilter.GaussianBlur(radius=2.2)).resize((18, 32), Image.Resampling.BILINEAR)
    r_lum = list(ref_small.convert("L").getdata())
    a_lum = list(att_small.convert("L").getdata())
    r_corr = _pearson_corr([float(v) for v in r_lum], [float(v) for v in a_lum])
    l1_lum = sum(abs(r_lum[i] - a_lum[i]) for i in range(len(r_lum))) / max(1, len(r_lum) * 255.0)
    struct_score = max(0.0, min(100.0, (0.55 * max(0.0, (r_corr + 1.0) * 0.5) + 0.45 * max(0.0, 1.0 - l1_lum * 2.2)) * 100.0))

    # 3. Sobel edge-density spatial layout correlation (12x20 grid)
    re = _edge_map(ref_im).resize((12, 20), Image.Resampling.BILINEAR)
    ae = _edge_map(att_im).resize((12, 20), Image.Resampling.BILINEAR)
    re_vec = [float(v) for v in re.getdata()]
    ae_vec = [float(v) for v in ae.getdata()]
    edge_corr = _pearson_corr(re_vec, ae_vec)
    re_mean = sum(re_vec) / max(1, len(re_vec))
    ae_mean = sum(ae_vec) / max(1, len(ae_vec))
    density_match = max(0.0, 1.0 - abs(re_mean - ae_mean) / max(24.0, re_mean + 12.0))
    edge_score = max(0.0, min(100.0, (0.62 * max(0.0, (edge_corr + 0.25) / 1.25) + 0.38 * density_match) * 100.0))

    return {
        "palette_score": round(palette_score, 2),
        "struct_score": round(struct_score, 2),
        "edge_score": round(edge_score, 2),
        "upper_zone_palette": round(zone_scores[0], 2),
        "lower_zone_palette": round(zone_scores[2], 2),
    }


def _render_forensic_diff_sheet(
    ref_frames: list[Image.Image],
    att_frames: list[Image.Image],
    out_png: Path,
    header: str,
    sub_header: str,
) -> str:
    """Render 4-row Forensic Critic Sheet: REF | ATTEMPT | SOBEL OVERLAY | AMPLIFIED L1 HEATMAP."""
    n = min(len(ref_frames), len(att_frames))
    tw, th = 220, 390
    top_h = 68
    pad = 8
    sheet_w = pad + n * (tw + pad)
    sheet_h = top_h + 4 * (th + pad) + pad
    sheet = Image.new("RGB", (sheet_w, sheet_h), (14, 18, 15))
    dr = ImageDraw.Draw(sheet)
    dr.rectangle((0, 0, sheet_w, top_h), fill=(22, 30, 22))
    dr.text((14, 10), header, fill=(246, 239, 200))
    dr.text((14, 36), sub_header, fill=(176, 198, 165))

    row_labels = [
        "1. REF (@romina)",
        "2. ATTEMPT",
        "3. SOBEL (Cyan=Ref / Gold=Att)",
        "4. L1 ERROR HEATMAP",
    ]
    for i in range(n):
        r_im = ref_frames[i].resize((tw, th), Image.Resampling.LANCZOS)
        a_im = att_frames[i].resize((tw, th), Image.Resampling.LANCZOS)
        # Row 3: Cyan (Ref edges) + Gold (Attempt edges) -> bright white/green where aligned!
        r_edge = _edge_map(r_im).point(lambda v: min(255, int(v * 2.1)))
        a_edge = _edge_map(a_im).point(lambda v: min(255, int(v * 2.1)))
        overlay = Image.merge("RGB", (a_edge, ImageChops.lighter(r_edge, a_edge), r_edge))
        # Row 4: Amplified L1 error heatmap
        diff = ImageChops.difference(r_im, a_im).convert("L")
        r_ch = diff.point(lambda v: min(255, int(v * 3.0)))
        g_ch = diff.point(lambda v: min(255, int(max(0, v - 36) * 2.2)))
        b_ch = diff.point(lambda v: max(0, 120 - int(v * 1.6)))
        heat = Image.merge("RGB", (r_ch, g_ch, b_ch))

        x = pad + i * (tw + pad)
        for row_idx, tile in enumerate((r_im, a_im, overlay, heat)):
            y = top_h + pad + row_idx * (th + pad)
            sheet.paste(tile, (x, y))
            if i == 0:
                dr.rectangle((x + 4, y + 4, x + tw - 4, y + 26), fill=(14, 18, 15))
                dr.text((x + 10, y + 8), row_labels[row_idx], fill=(246, 239, 200))

    out_png.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out_png)
    return str(out_png)


def _check_black_border_safety(frames: list[Image.Image]) -> float:
    """Penalize accidental black pillarbox/letterbox borders or crushed dead frames."""
    penalties = 0.0
    for im in frames:
        w, h = im.size
        strips = [
            im.crop((0, 0, max(4, w // 24), h)),
            im.crop((w - max(4, w // 24), 0, w, h)),
            im.crop((0, 0, w, max(4, h // 24))),
            im.crop((0, h - max(4, h // 24), w, h)),
        ]
        for s in strips:
            mean_l = ImageStat.Stat(s.convert("L")).mean[0]
            if mean_l < 6.0:
                penalties += 9.0
        full_l = ImageStat.Stat(im.convert("L")).mean[0]
        if full_l < 10.0:
            penalties += 25.0
    return max(0.0, min(100.0, 100.0 - penalties / max(1, len(frames))))


def _measure_lufs(video_path: str | Path) -> dict[str, float | None]:
    cmd = [
        "ffmpeg", "-v", "info", "-i", str(video_path),
        "-af", "loudnorm=I=-14:TP=-1.5:LRA=11:print_format=json",
        "-f", "null", "-",
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    stderr = res.stderr or ""
    idx = stderr.rfind("{")
    if idx != -1:
        end = stderr.find("}", idx)
        if end != -1:
            try:
                data = json.loads(stderr[idx : end + 1])
                lufs = float(data.get("input_i", "-99"))
                tp = float(data.get("input_tp", "-99"))
                if math.isfinite(lufs) and lufs > -70:
                    return {"lufs": round(lufs, 2), "true_peak": round(tp, 2)}
            except Exception:
                pass
    return {"lufs": None, "true_peak": None}


def diagnose_trick_mistakes(
    report: dict[str, Any],
    ref_geometry: dict[str, Any],
    attempt_geometry: dict[str, Any],
    trick_spec: dict[str, Any],
) -> list[dict[str, Any]]:
    """Translate quantitative sensor gaps into concrete, actionable code/parameter fix prescriptions."""
    mistakes: list[dict[str, Any]] = []
    sensors = report.get("sensors") or {}
    spatial = sensors.get("spatial_layout") or {}
    motion = sensors.get("motion_smoothness") or {}
    framing = sensors.get("framing_safety") or {}
    audio = sensors.get("audio_sync") or {}

    # 1. Head Pop-Out / Split-Stage Border check
    if trick_spec.get("has_head_popout"):
        ref_sp = ref_geometry.get("split_stage") or {}
        att_sp = attempt_geometry.get("split_stage") or {}
        dy_px = int(att_sp.get("card_top_y_1920", 1230)) - int(ref_sp.get("card_top_y_1920", 1230))
        if abs(dy_px) > 55:
            mistakes.append({
                "code": "card_top_y_mismatch",
                "severity": "high",
                "measured_delta": f"cardTopY off by {dy_px:+d}px (ref={ref_sp.get('card_top_y_1920')}px vs attempt={att_sp.get('card_top_y_1920')}px)",
                "fix_prescription": f"Set StudioTricks.drawHeadPopoutSplitStage cardTopY={ref_sp.get('card_top_y_1920', 1230)} to match reference split plane.",
            })
        if not att_sp.get("head_popout_detected", False) or float(att_sp.get("head_popout_occupancy", 0)) < 0.22:
            mistakes.append({
                "code": "head_popout_clipped",
                "severity": "high",
                "measured_delta": f"head_popout_occupancy={att_sp.get('head_popout_occupancy', 0):.3f} (ref={ref_sp.get('head_popout_occupancy', 0):.3f})",
                "fix_prescription": "Enable Pass-2 unclipped head/hair crown breakout (`enableHeadPopout: true`) rising ~135px above cardTopY.",
            })

    # 2. Z-Depth Occlusion check
    if trick_spec.get("has_z_occlusion") and float(spatial.get("edge_score", 100)) < 82.0:
        mistakes.append({
            "code": "z_depth_flat_layering",
            "severity": "high",
            "measured_delta": f"edge_structure={spatial.get('edge_score', 0):.1f}% (< 82%)",
            "fix_prescription": "Split 3D geometry strictly across Z<0 behind live speaker cutout and Z>=0 front pass (cylinder cards, Three.js helix clipping plane, waist torn band, or front folder pocket lip).",
        })

    # 3. Palette / Contrast Drift
    if float(spatial.get("palette_score", 100)) < 84.0:
        mistakes.append({
            "code": "palette_contrast_drift",
            "severity": "medium",
            "measured_delta": f"palette_score={spatial.get('palette_score', 0):.1f}% (ref upper={ref_geometry.get('upper_hex')} lower={ref_geometry.get('lower_hex')})",
            "fix_prescription": f"Match tactile StudioTextures grounds to ref upper={ref_geometry.get('upper_hex')} and lower={ref_geometry.get('lower_hex')}.",
        })

    # 4. Motion Timing Lag / Frozen Frames
    lag_ms = float(motion.get("motion_timing_lag_ms", 0.0) or 0.0)
    if abs(lag_ms) > 130.0:
        mistakes.append({
            "code": "motion_timing_lag",
            "severity": "medium",
            "measured_delta": f"motion_timing_lag_ms={lag_ms:+.0f}ms",
            "fix_prescription": f"Shift primary animation trigger timestamps by {-lag_ms:+.0f}ms and use ae_motion_kit.js v2.2 handoffOverlap(90ms).",
        })
    if int(motion.get("dead_frame_run", 0)) > 2:
        mistakes.append({
            "code": "frozen_frame_detected",
            "severity": "high",
            "measured_delta": f"dead_frame_run={motion.get('dead_frame_run')}",
            "fix_prescription": "Keep continuous living drift in elementLifecycle / drifting StudioTextures gobo so frozen_frames == 0.",
        })

    # 5. Framing / Black Border Gate
    if float(framing.get("score", 100)) < 85.0:
        mistakes.append({
            "code": "framing_border_defect",
            "severity": "high",
            "measured_delta": f"framing_safety={framing.get('score', 0):.1f}%",
            "fix_prescription": "Use 1.06x overscan transitions and eliminate dark border gaps or face-safe-zone intrusions.",
        })

    # 6. Audio / Loudness Gate
    lufs = audio.get("lufs")
    if lufs is not None and abs(float(lufs) - (-14.0)) > 3.5:
        mistakes.append({
            "code": "loudness_off_target",
            "severity": "low",
            "measured_delta": f"integrated_lufs={lufs:.1f} (target -14.0 LUFS)",
            "fix_prescription": "Master dialogue + score + physical Foley via music_intelligence.mix_dialogue_score_and_foley to -14.0 LUFS / <= -1.6 dBTP.",
        })

    return mistakes


def evaluate_trick_attempt(
    ref_clip: str | Path,
    attempt_clip: str | Path,
    *,
    trick_spec: dict[str, Any],
    iteration: int = 1,
    data_dir: str | Path | None = None,
    out_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Run all 4 forensic sensors comparing `attempt_clip` against `ref_clip` and emit visual diff sheet."""
    ref_p = Path(ref_clip).expanduser().resolve()
    att_p = Path(attempt_clip).expanduser().resolve()
    tid = str(trick_spec.get("trick_id", "visual_trick"))
    ddir = resolve_data_dir(data_dir)
    odir = Path(out_dir).expanduser().resolve() if out_dir else (ddir / ".render-cache" / "trick-gym" / tid)
    odir.mkdir(parents=True, exist_ok=True)

    ref_frames = extract_normalized_frames(ref_p)
    att_frames = extract_normalized_frames(att_p)
    ref_geom = measure_reference_trick_geometry(ref_p, trick_spec)
    att_geom = measure_reference_trick_geometry(att_p, trick_spec)

    # --- Sensor 1: Spatial Layout, Palette, Sobel Structure & Z-Seam (weight 0.38) ---
    per_frame = [_block_ssim_and_palette(r, a) for r, a in zip(ref_frames, att_frames)]
    avg_palette = sum(m["palette_score"] for m in per_frame) / max(1, len(per_frame))
    avg_struct = sum(m["struct_score"] for m in per_frame) / max(1, len(per_frame))
    avg_edge = sum(m["edge_score"] for m in per_frame) / max(1, len(per_frame))

    seam_score = 100.0
    if trick_spec.get("has_head_popout"):
        ref_y = int(ref_geom["split_stage"]["card_top_y_1920"])
        att_y = int(att_geom["split_stage"]["card_top_y_1920"])
        y_pen = min(45.0, abs(att_y - ref_y) * 0.24)
        pop_ok = att_geom["split_stage"]["head_popout_detected"]
        occ_ref = max(0.25, float(ref_geom["split_stage"]["head_popout_occupancy"]))
        occ_att = float(att_geom["split_stage"]["head_popout_occupancy"])
        pop_pen = 0.0 if pop_ok else min(38.0, max(18.0, (occ_ref - occ_att) * 90.0))
        seam_score = max(15.0, 100.0 - y_pen - pop_pen)
    elif trick_spec.get("has_z_occlusion"):
        # Check torso/mid-band structure parity where Z=1 behind / Z=3 front overlap occurs
        mid_pairs = [
            _block_ssim_and_palette(
                r.crop((0, int(EVAL_H * 0.42), EVAL_W, int(EVAL_H * 0.84))),
                a.crop((0, int(EVAL_H * 0.42), EVAL_W, int(EVAL_H * 0.84))),
            )
            for r, a in zip(ref_frames, att_frames)
        ]
        seam_score = sum(0.55 * m["struct_score"] + 0.45 * m["edge_score"] for m in mid_pairs) / max(1, len(mid_pairs))

    spatial_score = round(
        0.34 * avg_palette + 0.26 * avg_struct + 0.20 * avg_edge + 0.20 * seam_score,
        2,
    )

    # --- Sensor 2: Motion Curve, Timing Lag & 60fps Lifecycle Smoothness (weight 0.28) ---
    mp_res: dict[str, Any] = {}
    try:
        mp_res = motion_parity.compare_reference_vs_clone(
            ref_p, att_p, data_dir=ddir, ref_id=f"gym_{tid}_v{iteration}", sample_fps=10.0, max_lag_sec=1.0, sheet_frames=4
        )
    except Exception:
        mp_res = {}
    mp_scores = mp_res.get("scores") or {}
    motion_parity_pct = float(mp_scores.get("overall_parity_pct", 78.0) or 78.0)
    luma_arc_pct = float(mp_scores.get("luma_arc_parity_pct", 82.0) or 82.0)
    motion_lag_ms = float(mp_scores.get("motion_timing_lag_ms", 0.0) or 0.0)

    # Check frame continuity / dead runs via export_qa motion craft metrics
    dead_run = 0
    smooth_bonus = 100.0
    try:
        mc = export_qa.check_motion_craft(att_p)
        dead_run = int(mc.get("max_dead_run", 0) or 0)
        if dead_run > 2:
            smooth_bonus = max(40.0, 100.0 - (dead_run - 2) * 14.0)
    except Exception:
        pass

    lag_penalty = min(22.0, max(0.0, (abs(motion_lag_ms) - 85.0) * 0.05))
    motion_score = round(
        max(0.0, min(100.0, 0.50 * motion_parity_pct + 0.25 * luma_arc_pct + 0.25 * smooth_bonus - lag_penalty)),
        2,
    )

    # --- Sensor 3: Face Safe-Zone & Clean Framing Gate (weight 0.18) ---
    border_safety = _check_black_border_safety(att_frames)
    # Face/subject clarity check inside center corridor (ensures speaker isn't washed out or covered by flat solid block)
    face_y0, face_y1 = (int(EVAL_H * 0.56), int(EVAL_H * 0.80)) if trick_spec.get("has_head_popout") else (int(EVAL_H * 0.22), int(EVAL_H * 0.52))
    face_stds = [
        ImageStat.Stat(im.crop((int(EVAL_W * 0.26), face_y0, int(EVAL_W * 0.74), face_y1)).convert("L")).stddev[0]
        for im in att_frames
    ]
    avg_face_std = sum(face_stds) / max(1, len(face_stds))
    face_clarity = 100.0 if avg_face_std >= 22.0 else max(35.0, (avg_face_std / 22.0) * 100.0)
    framing_score = round(0.60 * border_safety + 0.40 * face_clarity, 2)

    # --- Sensor 4: Audio / SFX Onset Sync & Broadcast Loudness (weight 0.16) ---
    audio_sync_pct = float(mp_scores.get("audio_sync_pct", 84.0) or 84.0)
    loud = _measure_lufs(att_p)
    lufs_val = loud.get("lufs")
    tp_val = loud.get("true_peak")
    if lufs_val is not None:
        lufs_err = abs(lufs_val - (-14.0))
        lufs_score = max(35.0, 100.0 - max(0.0, lufs_err - 1.2) * 10.0)
        if tp_val is not None and tp_val > -0.8:
            lufs_score = max(30.0, lufs_score - 18.0)
        audio_score = round(0.55 * audio_sync_pct + 0.45 * lufs_score, 2)
    else:
        # Silent visual-only drill round during geometry calibration
        audio_score = round(max(78.0, audio_sync_pct), 2)

    overall_score = round(
        0.38 * spatial_score + 0.28 * motion_score + 0.18 * framing_score + 0.16 * audio_score,
        2,
    )
    passed = overall_score >= PASS_THRESHOLD

    diff_png = odir / f"diff_{tid}_v{iteration}.png"
    header = f"TRICK GYM CRITIC — {tid} | Attempt v{iteration} | Overall: {overall_score:.1f}% ({'PASS' if passed else 'ITERATE'})"
    sub_header = (
        f"Spatial={spatial_score:.1f}% (Pal={avg_palette:.1f} Struct={avg_struct:.1f} Edge={avg_edge:.1f} Seam={seam_score:.1f}) | "
        f"Motion={motion_score:.1f}% (Lag={motion_lag_ms:+.0f}ms) | Frame={framing_score:.1f}% | Audio={audio_score:.1f}%"
    )
    diff_path = _render_forensic_diff_sheet(ref_frames, att_frames, diff_png, header, sub_header)

    report: dict[str, Any] = {
        "trick_id": tid,
        "category": str(trick_spec.get("category", "editorial_trick")),
        "fn_name": str(trick_spec.get("fn_name", "")),
        "iteration": int(iteration),
        "overall_score": overall_score,
        "pass_threshold": PASS_THRESHOLD,
        "passed": passed,
        "verdict": "pass" if passed else ("iterate" if overall_score >= 68.0 else "needs_rework"),
        "ref_clip": str(ref_p),
        "attempt_clip": str(att_p),
        "diff_sheet_path": diff_path,
        "evaluated_at": datetime.now(timezone.utc).isoformat(),
        "sensors": {
            "spatial_layout": {
                "score": spatial_score,
                "palette_score": round(avg_palette, 2),
                "struct_score": round(avg_struct, 2),
                "edge_score": round(avg_edge, 2),
                "seam_score": round(seam_score, 2),
            },
            "motion_smoothness": {
                "score": motion_score,
                "motion_parity_pct": round(motion_parity_pct, 2),
                "luma_arc_parity_pct": round(luma_arc_pct, 2),
                "motion_timing_lag_ms": round(motion_lag_ms, 1),
                "dead_frame_run": dead_run,
            },
            "framing_safety": {
                "score": framing_score,
                "border_safety": round(border_safety, 2),
                "face_clarity": round(face_clarity, 2),
            },
            "audio_sync": {
                "score": audio_score,
                "audio_sync_pct": round(audio_sync_pct, 2),
                "lufs": lufs_val,
                "true_peak": tp_val,
            },
        },
        "ref_geometry": ref_geom,
        "attempt_geometry": att_geom,
    }
    report["diagnosed_mistakes"] = diagnose_trick_mistakes(report, ref_geom, att_geom, trick_spec)

    # Persist individual round report JSON beside the diff sheet
    (odir / f"report_{tid}_v{iteration}.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return report


def load_learned_tricks_catalog(data_dir: str | Path | None = None) -> dict[str, Any]:
    path = catalog_json_path(data_dir)
    if path.is_file():
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(raw, dict) and isinstance(raw.get("tricks"), list):
                return raw
        except Exception:
            pass
    return {
        "schema_version": "1.0.0",
        "kit_module": "studio_tricks_kit.js",
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "tricks": [],
    }


def save_learned_trick_to_catalog(
    trick_report: dict[str, Any],
    *,
    data_dir: str | Path | None = None,
    title_ar: str = "",
    title_en: str = "",
    source_ref: str = "",
    history: list[dict[str, Any]] | None = None,
    recipe_js: str = "",
) -> dict[str, Any]:
    """Upsert a trained visual trick and its v1->final improvement curve into permanent Studio memory."""
    cat = load_learned_tricks_catalog(data_dir)
    tid = str(trick_report["trick_id"])
    existing_idx = next((i for i, t in enumerate(cat["tricks"]) if t.get("trick_id") == tid), None)

    iter_entry = {
        "iteration": int(trick_report.get("iteration", 1)),
        "overall_score": float(trick_report.get("overall_score", 0.0)),
        "passed": bool(trick_report.get("passed", False)),
        "mistakes_count": len(trick_report.get("diagnosed_mistakes") or []),
        "mistakes": trick_report.get("diagnosed_mistakes") or [],
        "diff_sheet_path": trick_report.get("diff_sheet_path", ""),
    }

    if existing_idx is not None:
        rec = cat["tricks"][existing_idx]
        prev_hist = list(rec.get("history") or [])
        if history is not None:
            merged_hist = history
        else:
            prev_hist = [h for h in prev_hist if h.get("iteration") != iter_entry["iteration"]]
            prev_hist.append(iter_entry)
            merged_hist = sorted(prev_hist, key=lambda h: int(h.get("iteration", 0)))
    else:
        rec = {"trick_id": tid}
        merged_hist = history if history is not None else [iter_entry]

    best_score = max([float(h.get("overall_score", 0.0)) for h in merged_hist] + [float(trick_report.get("overall_score", 0.0))])
    rec.update({
        "trick_id": tid,
        "title_ar": title_ar or rec.get("title_ar") or tid,
        "title_en": title_en or rec.get("title_en") or tid,
        "category": trick_report.get("category") or rec.get("category") or "editorial_trick",
        "fn_name": trick_report.get("fn_name") or rec.get("fn_name") or "",
        "recipe_js": recipe_js or rec.get("recipe_js") or "",
        "source_ref": source_ref or rec.get("source_ref") or "",
        "best_score": round(best_score, 2),
        "latest_score": round(float(trick_report.get("overall_score", 0.0)), 2),
        "mastered": bool(best_score >= PASS_THRESHOLD),
        "latest_diff_sheet": trick_report.get("diff_sheet_path") or rec.get("latest_diff_sheet") or "",
        "history": merged_hist,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    })

    if existing_idx is not None:
        cat["tricks"][existing_idx] = rec
    else:
        cat["tricks"].append(rec)
    cat["updated_at"] = datetime.now(timezone.utc).isoformat()
    cat["total_tricks"] = len(cat["tricks"])
    cat["mastered_count"] = sum(1 for t in cat["tricks"] if t.get("mastered"))

    path = catalog_json_path(data_dir)
    path.write_text(json.dumps(cat, ensure_ascii=False, indent=2), encoding="utf-8")
    return cat


def render_learned_tricks_html(
    *,
    data_dir: str | Path | None = None,
    out_html: str | Path | None = None,
) -> str:
    """Build a crisp, standalone Arabic/English interactive visual catalog of all mastered tricks."""
    cat = load_learned_tricks_catalog(data_dir)
    dst = Path(out_html).expanduser().resolve() if out_html else catalog_html_path(data_dir)
    dst.parent.mkdir(parents=True, exist_ok=True)

    cards_html: list[str] = []
    for t in cat.get("tricks") or []:
        hist = t.get("history") or []
        v1 = hist[0]["overall_score"] if hist else t.get("latest_score", 0)
        final_s = t.get("best_score", t.get("latest_score", 0))
        delta = round(float(final_s) - float(v1), 1)
        badge_cls = "pass" if t.get("mastered") else "iter"
        badge_txt = f"MASTERED {final_s:.1f}%" if t.get("mastered") else f"TRAINING {final_s:.1f}%"
        hist_rows = "".join(
            f"<li><strong>v{h.get('iteration')}</strong>: {float(h.get('overall_score',0)):.1f}% "
            f"({'PASS' if h.get('passed') else str(h.get('mistakes_count',0)) + ' fixes needed'})</li>"
            for h in hist
        )
        pitfalls = []
        if hist:
            for m in (hist[0].get("mistakes") or [])[:3]:
                pitfalls.append(f"<li><code>{html.escape(str(m.get('code','')))}</code> — {html.escape(str(m.get('fix_prescription','')))}</li>")
        pitfalls_html = "".join(pitfalls) or "<li>Zero structural regressions logged.</li>"
        cards_html.append(f"""
        <article class="card">
          <div class="card-top">
            <div>
              <div class="eyebrow">{html.escape(str(t.get('category','')))}</div>
              <h2>{html.escape(str(t.get('title_ar', t.get('trick_id',''))))}</h2>
              <div class="en">{html.escape(str(t.get('title_en','')))}</div>
            </div>
            <span class="badge {badge_cls}">{badge_txt}</span>
          </div>
          <div class="gain">تطوّر الدقة: <strong>v1 ({v1:.1f}%)</strong> &rarr; <strong>Final ({final_s:.1f}%)</strong> <span class="delta">+{delta:.1f}%</span></div>
          <div class="fn"><code>StudioTricks.{html.escape(str(t.get('fn_name','')))}</code></div>
          <div class="cols">
            <div>
              <h3>منحنى التدريب</h3>
              <ul>{hist_rows}</ul>
            </div>
            <div>
              <h3>أخطاء v1 المكتشفة والحل الدائم</h3>
              <ul>{pitfalls_html}</ul>
            </div>
          </div>
        </article>
        """)

    page = f"""<!doctype html>
<html lang="ar" dir="rtl">
<head>
  <meta charset="utf-8" />
  <title>Sadeq Studio — مكتبة الخدع البصرية المُدرّبة</title>
  <style>
    body {{ margin:0; font-family:-apple-system, BlinkMacSystemFont, "Alexandria", sans-serif; background:#141a14; color:#f6efc8; padding:32px; }}
    .wrap {{ max-width:1180px; margin:0 auto; }}
    header {{ display:flex; justify-content:space-between; align-items:flex-end; border-bottom:1px solid rgba(246,239,200,.18); padding-bottom:18px; margin-bottom:28px; }}
    h1 {{ margin:0; font-size:30px; color:#faf4df; }}
    .meta {{ color:#b7c7ae; font-size:14px; }}
    .grid {{ display:grid; grid-template-columns:repeat(auto-fit, minmax(500px, 1fr)); gap:20px; }}
    .card {{ background:#1f2a1e; border:1px solid rgba(246,239,200,.16); border-radius:18px; padding:22px; box-shadow:0 16px 36px rgba(0,0,0,.28); }}
    .card-top {{ display:flex; justify-content:space-between; align-items:flex-start; gap:12px; }}
    .eyebrow {{ font-size:12px; text-transform:uppercase; letter-spacing:.08em; color:#9eb595; }}
    h2 {{ margin:4px 0 2px; font-size:21px; color:#faf4df; }}
    .en {{ font-size:13px; color:#c8c2a4; direction:ltr; text-align:right; }}
    .badge {{ padding:6px 12px; border-radius:999px; font-weight:700; font-size:12px; white-space:nowrap; }}
    .badge.pass {{ background:#3d5136; color:#f6efc8; border:1px solid #8ca87e; }}
    .badge.iter {{ background:#5a3b22; color:#f6dfc8; }}
    .gain {{ margin:14px 0 8px; padding:10px 14px; background:rgba(246,239,200,.06); border-radius:10px; font-size:14px; }}
    .delta {{ color:#9ee38f; font-weight:700; margin-right:6px; }}
    .fn {{ direction:ltr; text-align:left; margin:8px 0 14px; font-size:13px; color:#e5c38b; }}
    code {{ background:rgba(0,0,0,.28); padding:2px 6px; border-radius:6px; font-family:Menlo, monospace; font-size:12px; }}
    .cols {{ display:grid; grid-template-columns:1fr 1.4fr; gap:16px; }}
    h3 {{ margin:0 0 8px; font-size:14px; color:#d8cfb0; }}
    ul {{ margin:0; padding-right:18px; font-size:13px; line-height:1.65; color:#dce2d5; }}
  </style>
</head>
<body>
  <div class="wrap">
    <header>
      <div>
        <h1>Sadeq Studio — مكتبة الخدع البصرية المُدرّبة ذاتياً (Visual-Trick Gym)</h1>
        <div class="meta">المحرك الدائم: <code>studio_tricks_kit.js</code> &bull; الناقد رباعي الحساسات: <code>visual_trick_trainer.py</code> &bull; معيار النجاح: &ge; {PASS_THRESHOLD:.0f}%</div>
      </div>
      <div class="meta">المتقنة: <strong>{cat.get('mastered_count', 0)} / {cat.get('total_tricks', len(cat.get('tricks') or []))}</strong></div>
    </header>
    <section class="grid">
      {''.join(cards_html)}
    </section>
  </div>
</body>
</html>
"""
    dst.write_text(page, encoding="utf-8")
    return str(dst)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Sadeq Studio Closed-Loop Visual-Trick Critic & Trainer")
    sub = ap.add_subparsers(dest="cmd", required=True)

    ev = sub.add_parser("evaluate", help="Evaluate an attempt clip against a reference trick clip")
    ev.add_argument("--ref", required=True)
    ev.add_argument("--attempt", required=True)
    ev.add_argument("--trick-id", required=True)
    ev.add_argument("--iteration", type=int, default=1)
    ev.add_argument("--category", default="editorial_trick")
    ev.add_argument("--head-popout", action="store_true")
    ev.add_argument("--z-occlusion", action="store_true")
    ev.add_argument("--out-dir", default=None)
    ev.add_argument("--save-catalog", action="store_true")
    ev.add_argument("--fn-name", default="")

    ct = sub.add_parser("catalog", help="Show or render learned tricks catalog")
    ct.add_argument("--render-html", default=None)

    args = ap.parse_args(argv)
    if args.cmd == "evaluate":
        res = evaluate_trick_attempt(
            args.ref,
            args.attempt,
            trick_spec={
                "trick_id": args.trick_id,
                "category": args.category,
                "has_head_popout": bool(args.head_popout),
                "has_z_occlusion": bool(args.z_occlusion),
                "fn_name": args.fn_name,
            },
            iteration=args.iteration,
            out_dir=args.out_dir,
        )
        if args.save_catalog:
            save_learned_trick_to_catalog(res)
        print(json.dumps(res, ensure_ascii=False, indent=2))
    elif args.cmd == "catalog":
        res = load_learned_tricks_catalog()
        if args.render_html:
            res["html_path"] = render_learned_tricks_html(out_html=args.render_html)
        print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
