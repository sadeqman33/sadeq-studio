#!/usr/bin/env python3
"""
Sadeq Studio — Native Closed-Loop Motion, Easing & Audio/SFX Parity Engine.

Original Python + FFmpeg + Pillow (+ optional NumPy) implementation for
Sadeq Studio's Reference-vs-Clone verification loop:
  1. Extracts 10 fps temporal motion-activity curves, luminance trajectories,
     and motion-burst easing/spring signatures (snap_cut, easeOutCubic,
     easeInOut_bell, spring_overshoot, sustained_motion).
  2. Extracts 100 ms audio/SFX RMS & onset-flux envelopes for both reference
     and clone videos.
  3. Computes sub-frame cross-correlation timing lag (ms), rhythm similarity,
     audio/SFX alignment, luminance-arc parity, blurred structural layout
     similarity (content-agnostic across different faces/languages), and
     pinpointed per-timestamp drift suggestions for surgical iteration.
  4. Renders a labeled 3-row Reference | Clone | Amplified-Diff visual proof
     sheet PNG inside <data_dir>/.render-cache/ (source media strictly read-only).
"""
from __future__ import annotations

import argparse
import array
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

try:
    import numpy as _np
except Exception:
    _np = None

try:
    from PIL import Image, ImageDraw, ImageFilter, ImageFont
except Exception:
    Image = ImageDraw = ImageFilter = ImageFont = None

SCHEMA_VERSION = "sadeq.motion_parity.v1"
DEFAULT_SAMPLE_FPS = 10.0
DEFAULT_MAX_DURATION = 60.0
DEFAULT_MAX_LAG_SEC = 1.5
FRAME_W = 96
FRAME_H = 160
AUDIO_SR = 16000


def _bin_path(name: str) -> str:
    found = shutil.which(name)
    if found:
        return found
    for prefix in ("/opt/homebrew/bin", "/usr/local/bin", "/usr/bin"):
        cand = Path(prefix) / name
        if cand.is_file():
            return str(cand)
    return name


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + f".tmp.{os.getpid()}")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def _atomic_save_png(img: Any, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f".tmp.{os.getpid()}.png")
    img.save(str(tmp), format="PNG", optimize=True)
    os.replace(tmp, path)


def _probe_video(path: Path) -> dict[str, Any]:
    cmd = [
        _bin_path("ffprobe"),
        "-v", "error",
        "-show_format",
        "-show_streams",
        "-of", "json",
        str(path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
    if res.returncode != 0:
        raise ValueError(f"ffprobe failed on {path.name}: {(res.stderr or '').strip()[:160]}")
    data = json.loads(res.stdout or "{}")
    streams = data.get("streams") or []
    vstr = next((s for s in streams if s.get("codec_type") == "video"), None)
    astr = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if not vstr:
        raise ValueError(f"No video stream found in {path.name}")
    dur = float((data.get("format") or {}).get("duration") or vstr.get("duration") or 0.0)
    w = int(vstr.get("width") or 0)
    h = int(vstr.get("height") or 0)
    fps_raw = str(vstr.get("r_frame_rate") or vstr.get("avg_frame_rate") or "30/1")
    try:
        num, den = fps_raw.split("/")
        fps = round(float(num) / max(1.0, float(den)), 2)
    except Exception:
        fps = 30.0
    return {
        "path": str(path),
        "duration": round(max(0.0, dur), 3),
        "width": w,
        "height": h,
        "fps": fps,
        "has_audio": astr is not None,
    }


def _decode_gray_sequence(path: Path, sample_fps: float, max_duration: float) -> list[bytes]:
    """Decode compact grayscale sequence in a single fast FFmpeg pipe."""
    cmd = [
        _bin_path("ffmpeg"),
        "-hide_banner", "-loglevel", "error",
        "-t", f"{max_duration:.3f}",
        "-i", str(path),
        "-vf", f"fps={sample_fps:.4f},scale={FRAME_W}:{FRAME_H}:flags=bilinear,format=gray",
        "-f", "rawvideo", "-pix_fmt", "gray", "-",
    ]
    res = subprocess.run(cmd, capture_output=True, timeout=45)
    if res.returncode != 0:
        raise RuntimeError(f"ffmpeg frame decode failed for {path.name}: {res.stderr.decode('utf-8', 'ignore')[:160]}")
    raw = res.stdout or b""
    frame_size = FRAME_W * FRAME_H
    n = len(raw) // frame_size
    return [raw[i * frame_size : (i + 1) * frame_size] for i in range(n)]


def _classify_burst_easing(seg: list[float]) -> str:
    """Classify the easing / spring character of a motion-activity burst."""
    if len(seg) <= 2:
        return "snap_cut"
    peak_val = max(seg)
    if peak_val <= 1e-6:
        return "linear_drift"
    peak_idx = seg.index(peak_val)
    n = len(seg)
    # Check for spring rebound / secondary overshoot peak after initial drop
    if peak_idx + 2 < n:
        tail = seg[peak_idx + 1 :]
        for j in range(1, len(tail) - 1):
            if tail[j] > tail[j - 1] * 1.15 and tail[j] >= tail[j + 1] and tail[j] >= peak_val * 0.28:
                return "spring_overshoot"
    rel_peak = peak_idx / max(1, n - 1)
    mean_ratio = (sum(seg) / n) / peak_val
    if mean_ratio >= 0.72 and n >= 5:
        return "sustained_motion"
    if rel_peak <= 0.30:
        return "easeOutCubic_decel"
    if rel_peak >= 0.70:
        return "easeInCubic_accel"
    return "easeInOut_bell"


def extract_motion_curve(
    video_path: str | Path,
    *,
    sample_fps: float = DEFAULT_SAMPLE_FPS,
    max_duration: float = DEFAULT_MAX_DURATION,
) -> dict[str, Any]:
    """Extract temporal motion-activity curve, luminance trajectory, and burst easing profiles."""
    vp = Path(video_path).expanduser().resolve()
    if not vp.is_file():
        raise FileNotFoundError(f"Video not found: {vp}")
    sample_fps = max(2.0, min(30.0, float(sample_fps)))
    meta = _probe_video(vp)
    frames = _decode_gray_sequence(vp, sample_fps, min(max_duration, max(1.0, meta["duration"] + 0.25)))
    n = len(frames)
    if n == 0:
        raise ValueError(f"Could not decode any frames from {vp.name}")

    luma: list[float] = []
    activity_raw: list[float] = []

    if _np is not None:
        arr = _np.stack([_np.frombuffer(f, dtype=_np.uint8) for f in frames], axis=0).astype(_np.float32) / 255.0
        luma = [round(float(x), 4) for x in _np.mean(arr, axis=1)]
        if n > 1:
            diffs = _np.mean(_np.abs(_np.diff(arr, axis=0)), axis=1)
            activity_raw = [0.0] + [float(x) for x in diffs]
        else:
            activity_raw = [0.0]
    else:
        for f in frames:
            luma.append(round(sum(f) / (len(f) * 255.0), 4))
        activity_raw = [0.0]
        for i in range(1, n):
            prev_f, cur_f = frames[i - 1], frames[i]
            # Fast subsampled mean abs diff (every 2nd pixel -> 7,680 px, <1ms per frame)
            s = sum(abs(cur_f[j] - prev_f[j]) for j in range(0, len(cur_f), 2))
            activity_raw.append(s / ((len(cur_f) // 2) * 255.0))

    max_act = max(activity_raw) if activity_raw else 0.0
    norm_scale = max(max_act, 0.04)
    activity_norm = [round(min(1.0, v / norm_scale), 4) for v in activity_raw]
    timestamps = [round(i / sample_fps, 3) for i in range(n)]

    # Detect distinct motion bursts above adaptive threshold
    active_thresh = max(0.18, (sum(activity_norm) / max(1, n)) * 1.15)
    bursts: list[dict[str, Any]] = []
    in_burst = False
    b_start = 0
    for i, val in enumerate(activity_norm):
        if val >= active_thresh and not in_burst:
            in_burst = True
            b_start = i
        elif (val < active_thresh * 0.65 or i == n - 1) and in_burst:
            b_end = i if val >= active_thresh * 0.65 else i - 1
            seg = activity_norm[b_start : b_end + 1]
            if seg:
                pk_val = max(seg)
                pk_idx = b_start + seg.index(pk_val)
                bursts.append({
                    "start_sec": round(b_start / sample_fps, 3),
                    "peak_sec": round(pk_idx / sample_fps, 3),
                    "end_sec": round(b_end / sample_fps, 3),
                    "duration_sec": round(max(1, b_end - b_start + 1) / sample_fps, 3),
                    "peak_energy": round(pk_val, 3),
                    "raw_peak_delta": round(activity_raw[pk_idx], 4),
                    "easing_profile": _classify_burst_easing(seg),
                })
            in_burst = False

    hold_frames = sum(1 for v in activity_raw if v < 0.012)
    easing_counts: dict[str, int] = {}
    for b in bursts:
        ep = b["easing_profile"]
        easing_counts[ep] = easing_counts.get(ep, 0) + 1
    dominant_easing = max(easing_counts, key=easing_counts.get) if easing_counts else "linear_drift"

    return {
        "video": meta,
        "sample_fps": sample_fps,
        "frame_count": n,
        "timestamps": timestamps,
        "activity_raw": [round(v, 4) for v in activity_raw],
        "activity_norm": activity_norm,
        "luma": luma,
        "mean_activity": round(sum(activity_raw) / max(1, n), 4),
        "peak_activity": round(max_act, 4),
        "hold_ratio": round(hold_frames / max(1, n), 3),
        "burst_count": len(bursts),
        "dominant_easing": dominant_easing,
        "easing_counts": easing_counts,
        "bursts": bursts[:40],
    }


def extract_audio_envelope(
    video_path: str | Path,
    *,
    hop_ms: float = 100.0,
    max_duration: float = DEFAULT_MAX_DURATION,
) -> dict[str, Any]:
    """Extract normalized 100ms RMS & onset-flux audio/SFX envelope."""
    vp = Path(video_path).expanduser().resolve()
    hop_s = max(0.02, float(hop_ms) / 1000.0)
    cmd = [
        _bin_path("ffmpeg"),
        "-hide_banner", "-loglevel", "error",
        "-t", f"{max_duration:.3f}",
        "-i", str(vp),
        "-vn", "-ac", "1", "-ar", str(AUDIO_SR),
        "-f", "s16le", "-",
    ]
    res = subprocess.run(cmd, capture_output=True, timeout=30)
    raw = res.stdout or b""
    if res.returncode != 0 or len(raw) < 64:
        return {"has_audio": False, "hop_ms": hop_ms, "rms_norm": [], "onset_norm": []}

    hop_samples = max(1, int(round(AUDIO_SR * hop_s)))
    if _np is not None:
        samples = _np.frombuffer(raw[: (len(raw) // 2) * 2], dtype=_np.int16).astype(_np.float32) / 32768.0
        n_hops = len(samples) // hop_samples
        if n_hops == 0:
            return {"has_audio": False, "hop_ms": hop_ms, "rms_norm": [], "onset_norm": []}
        blocks = samples[: n_hops * hop_samples].reshape((n_hops, hop_samples))
        rms_vals = [float(x) for x in _np.sqrt(_np.mean(blocks * blocks, axis=1) + 1e-10)]
    else:
        arr = array.array("h")
        arr.frombytes(raw[: (len(raw) // 2) * 2])
        n_hops = len(arr) // hop_samples
        if n_hops == 0:
            return {"has_audio": False, "hop_ms": hop_ms, "rms_norm": [], "onset_norm": []}
        rms_vals = []
        for i in range(n_hops):
            base = i * hop_samples
            # Sample every 4th PCM sample for ultra-fast stdlib RMS (~400 samples/hop)
            ss = 0.0
            cnt = 0
            for j in range(base, base + hop_samples, 4):
                v = arr[j] / 32768.0
                ss += v * v
                cnt += 1
            rms_vals.append(math.sqrt(ss / max(1, cnt) + 1e-10))

    peak_rms = max(rms_vals) if rms_vals else 1e-6
    rms_norm = [round(min(1.0, v / max(peak_rms, 1e-4)), 4) for v in rms_vals]
    onsets = [0.0] + [max(0.0, rms_norm[i] - rms_norm[i - 1]) for i in range(1, len(rms_norm))]
    peak_on = max(onsets) if onsets else 1e-4
    onset_norm = [round(min(1.0, v / max(peak_on, 0.05)), 4) for v in onsets]
    return {
        "has_audio": True,
        "hop_ms": hop_ms,
        "frame_count": len(rms_norm),
        "rms_norm": rms_norm,
        "onset_norm": onset_norm,
    }


def _cosine_sim(a: list[float], b: list[float]) -> float:
    n = min(len(a), len(b))
    if n == 0:
        return 0.0
    dot = sum(a[i] * b[i] for i in range(n))
    na = math.sqrt(sum(a[i] * a[i] for i in range(n)))
    nb = math.sqrt(sum(b[i] * b[i] for i in range(n)))
    if na <= 1e-9 or nb <= 1e-9:
        return 1.0 if (na <= 1e-9 and nb <= 1e-9) else 0.0
    return max(0.0, min(1.0, dot / (na * nb)))


def _cross_correlate_lag(ref: list[float], clone: list[float], step_ms: float, max_lag_sec: float) -> dict[str, Any]:
    """Find best temporal lag (in ms) maximizing cosine similarity between two activity/onset curves.

    Convention: lag_ms > 0 means clone occurs LATER than reference (clone[i + lag] aligns with ref[i]).
    """
    n = min(len(ref), len(clone))
    if n < 4:
        return {"lag_ms": 0.0, "best_sim": _cosine_sim(ref, clone), "zero_lag_sim": _cosine_sim(ref, clone)}
    max_shift = min(n // 3, max(1, int(round((max_lag_sec * 1000.0) / max(1.0, step_ms)))))
    sims: dict[int, float] = {}
    for shift in range(-max_shift, max_shift + 1):
        if shift >= 0:
            r_seg = ref[: n - shift]
            c_seg = clone[shift:n]
        else:
            r_seg = ref[-shift:n]
            c_seg = clone[: n + shift]
        sims[shift] = _cosine_sim(r_seg, c_seg)

    zero_sim = sims.get(0, 0.0)
    best_shift = max(sims, key=lambda k: (sims[k], -abs(k)))
    best_sim = sims[best_shift]

    # Parabolic sub-step refinement when interior peak exists
    refined_shift = float(best_shift)
    if (best_shift - 1) in sims and (best_shift + 1) in sims:
        y_l, y_c, y_r = sims[best_shift - 1], sims[best_shift], sims[best_shift + 1]
        denom = (y_l - 2.0 * y_c + y_r)
        if abs(denom) > 1e-9:
            delta = 0.5 * (y_l - y_r) / denom
            if abs(delta) <= 0.5:
                refined_shift = best_shift + delta

    return {
        "lag_ms": round(refined_shift * step_ms, 1),
        "best_sim": round(best_sim, 4),
        "zero_lag_sim": round(zero_sim, 4),
    }


def _extract_rgb_frame_pil(video_path: Path, timestamp_sec: float, w: int = 216, h: int = 384) -> Any:
    if Image is None:
        return None
    cmd = [
        _bin_path("ffmpeg"),
        "-hide_banner", "-loglevel", "error",
        "-ss", f"{max(0.0, timestamp_sec):.3f}",
        "-i", str(video_path),
        "-frames:v", "1",
        "-vf", f"scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:color=#111318",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
    ]
    res = subprocess.run(cmd, capture_output=True, timeout=20)
    raw = res.stdout or b""
    if res.returncode != 0 or len(raw) < w * h * 3:
        return Image.new("RGB", (w, h), (17, 19, 24))
    return Image.frombytes("RGB", (w, h), raw[: w * h * 3])


def _blurred_structural_similarity_and_heatmap(ref_img: Any, clone_img: Any) -> tuple[float, Any]:
    """Compare blurred spatial structure (content-agnostic) & produce amplified diff heatmap."""
    if Image is None or ref_img is None or clone_img is None:
        return 0.5, None
    r_blur = ref_img.resize((72, 128)).filter(ImageFilter.GaussianBlur(radius=2.5))
    c_blur = clone_img.resize((72, 128)).filter(ImageFilter.GaussianBlur(radius=2.5))
    rb = r_blur.tobytes()
    cb = c_blur.tobytes()
    mae = sum(abs(rb[i] - cb[i]) for i in range(len(rb))) / (len(rb) * 255.0)
    sim = max(0.0, min(1.0, 1.0 - mae * 1.45))

    # Build amplified visual diff heatmap at full tile resolution
    w, h = ref_img.size
    rf = ref_img.filter(ImageFilter.GaussianBlur(radius=1.2)).tobytes()
    cf = clone_img.filter(ImageFilter.GaussianBlur(radius=1.2)).tobytes()
    if _np is not None:
        ra = _np.frombuffer(rf, dtype=_np.uint8).reshape((h, w, 3)).astype(_np.float32)
        ca = _np.frombuffer(cf, dtype=_np.uint8).reshape((h, w, 3)).astype(_np.float32)
        diff = _np.mean(_np.abs(ra - ca), axis=2) / 255.0  # 0..1
        amp = _np.clip(diff * 2.2, 0.0, 1.0)
        # Clean scientific dark-navy -> cyan -> amber -> crimson heatmap
        hr = _np.clip((amp - 0.25) * 1.6, 0.0, 1.0) * 245 + 10
        hg = _np.clip(_np.where(amp < 0.55, amp * 1.6, (1.0 - amp) * 1.9), 0.0, 1.0) * 210 + 16
        hb = _np.clip(1.0 - amp * 1.5, 0.0, 1.0) * 130 + 24
        heat = _np.stack([hr, hg, hb], axis=2).astype(_np.uint8)
        heat_img = Image.fromarray(heat, mode="RGB")
    else:
        heat_bytes = bytearray(w * h * 3)
        for px in range(w * h):
            i = px * 3
            d = (abs(rf[i] - cf[i]) + abs(rf[i + 1] - cf[i + 1]) + abs(rf[i + 2] - cf[i + 2])) / (3.0 * 255.0)
            amp = min(1.0, d * 2.2)
            heat_bytes[i] = int(min(255, max(10, (amp - 0.25) * 1.6 * 245 + 10)))
            g_u = amp * 1.6 if amp < 0.55 else (1.0 - amp) * 1.9
            heat_bytes[i + 1] = int(min(255, max(16, g_u * 210 + 16)))
            heat_bytes[i + 2] = int(min(255, max(24, (1.0 - amp * 1.5) * 130 + 24)))
        heat_img = Image.frombytes("RGB", (w, h), bytes(heat_bytes))
    return round(sim, 4), heat_img


def _extract_coarse_gray_frame(path: Path, t_sec: float, w: int = 24, h: int = 42) -> bytes | None:
    """Fallback low-pass structural frame via FFmpeg when Pillow is unavailable."""
    cmd = [
        _bin_path("ffmpeg"),
        "-hide_banner", "-loglevel", "error",
        "-ss", f"{max(0.0, t_sec):.3f}",
        "-i", str(path),
        "-frames:v", "1",
        "-vf", f"scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:black,gblur=sigma=1.2",
        "-pix_fmt", "gray",
        "-f", "rawvideo",
        "pipe:1",
    ]
    res = subprocess.run(cmd, capture_output=True, timeout=15)
    expected = w * h
    if res.returncode != 0 or len(res.stdout) < expected:
        return None
    return res.stdout[:expected]


def _render_parity_sheet(
    ref_path: Path,
    clone_path: Path,
    timestamps: list[float],
    header_line: str,
    sub_line: str,
    out_png: Path,
) -> tuple[float, list[dict[str, Any]]]:
    """Render 3-row visual proof sheet (REF | CLONE | DIFF HEATMAP) and return mean structural similarity."""
    if Image is None:
        frame_scores_fb: list[dict[str, Any]] = []
        for ts in timestamps:
            rg = _extract_coarse_gray_frame(ref_path, ts)
            cg = _extract_coarse_gray_frame(clone_path, ts)
            if rg and cg and len(rg) == len(cg):
                if _np is not None:
                    ra = _np.frombuffer(rg, dtype=_np.uint8).astype(_np.float32)
                    ca = _np.frombuffer(cg, dtype=_np.uint8).astype(_np.float32)
                    mae = float(_np.mean(_np.abs(ra - ca))) / 255.0
                else:
                    mae = sum(abs(a - b) for a, b in zip(rg, cg)) / (len(rg) * 255.0)
                sim = round(max(0.0, min(1.0, 1.0 - mae * 1.45)), 4)
            else:
                sim = 0.5
            frame_scores_fb.append({"t_sec": round(ts, 2), "structure_similarity": sim})
        mean_fb = sum(f["structure_similarity"] for f in frame_scores_fb) / max(1, len(frame_scores_fb))
        return round(mean_fb, 4), frame_scores_fb
    tile_w, tile_h = 200, 356
    pad = 8
    label_col = 72
    header_h = 74
    cols = len(timestamps)
    canvas_w = label_col + cols * (tile_w + pad) + pad
    canvas_h = header_h + 3 * (tile_h + pad) + 28
    sheet = Image.new("RGB", (canvas_w, canvas_h), (15, 17, 23))
    draw = ImageDraw.Draw(sheet)

    try:
        font_hdr = ImageFont.truetype("/System/Library/Fonts/Helvetica.ttc", 22)
        font_sub = ImageFont.truetype("/System/Library/Fonts/Helvetica.ttc", 14)
        font_tag = ImageFont.truetype("/System/Library/Fonts/Helvetica.ttc", 13)
    except Exception:
        font_hdr = font_sub = font_tag = ImageFont.load_default()

    draw.rectangle([0, 0, canvas_w, header_h - 4], fill=(22, 25, 34))
    draw.text((16, 12), header_line, fill=(244, 246, 252), font=font_hdr)
    draw.text((16, 44), sub_line, fill=(168, 178, 198), font=font_sub)

    row_labels = [("REF", (120, 198, 255)), ("CLONE", (110, 235, 175)), ("DIFF", (255, 168, 92))]
    for r_idx, (r_name, r_col) in enumerate(row_labels):
        y0 = header_h + r_idx * (tile_h + pad)
        draw.text((12, y0 + tile_h // 2 - 8), r_name, fill=r_col, font=font_sub)

    frame_scores: list[dict[str, Any]] = []
    for c_idx, ts in enumerate(timestamps):
        x0 = label_col + pad + c_idx * (tile_w + pad)
        r_img = _extract_rgb_frame_pil(ref_path, ts, tile_w, tile_h)
        c_img = _extract_rgb_frame_pil(clone_path, ts, tile_w, tile_h)
        sim, diff_img = _blurred_structural_similarity_and_heatmap(r_img, c_img)
        frame_scores.append({"t_sec": round(ts, 2), "structure_similarity": sim})

        for r_idx, tile in enumerate((r_img, c_img, diff_img)):
            y0 = header_h + r_idx * (tile_h + pad)
            if tile is not None:
                sheet.paste(tile, (x0, y0))
            draw.rectangle([x0, y0, x0 + tile_w - 1, y0 + tile_h - 1], outline=(44, 50, 66), width=1)
            # Timestamp & score pill on bottom of each column
            if r_idx == 0:
                draw.rectangle([x0 + 4, y0 + 4, x0 + 66, y0 + 24], fill=(12, 14, 20))
                draw.text((x0 + 9, y0 + 7), f"{ts:.2f}s", fill=(235, 240, 250), font=font_tag)
            elif r_idx == 2:
                pct = int(round(sim * 100))
                col = (105, 230, 165) if pct >= 75 else ((248, 196, 86) if pct >= 55 else (246, 102, 102))
                draw.rectangle([x0 + 4, y0 + tile_h - 24, x0 + 82, y0 + tile_h - 4], fill=(12, 14, 20))
                draw.text((x0 + 9, y0 + tile_h - 21), f"SIM {pct}%", fill=col, font=font_tag)

    _atomic_save_png(sheet, out_png)
    mean_sim = sum(f["structure_similarity"] for f in frame_scores) / max(1, len(frame_scores))
    return round(mean_sim, 4), frame_scores


def _pinpoint_drifts(
    ref_curve: dict[str, Any],
    clone_curve: dict[str, Any],
    ref_aud: dict[str, Any],
    clone_aud: dict[str, Any],
    sample_fps: float,
    motion_lag_ms: float,
) -> list[dict[str, Any]]:
    """Identify up to 5 concrete timestamps where Clone deviates most from Reference."""
    ra = ref_curve["activity_norm"]
    ca = clone_curve["activity_norm"]
    rl = ref_curve["luma"]
    cl = clone_curve["luma"]
    n = min(len(ra), len(ca), len(rl), len(cl))
    if n == 0:
        return []

    win = max(5, int(round(sample_fps * 1.0)))  # 1-second windows
    drifts: list[dict[str, Any]] = []
    if abs(motion_lag_ms) >= 140.0:
        direction = "متأخر" if motion_lag_ms > 0 else "متقدم"
        action = "قدّم توقيت الضربات/الانتقالات" if motion_lag_ms > 0 else "أخّر توقيت الضربات/الانتقالات"
        drifts.append({
            "t_sec": 0.0,
            "kind": "global_timing_offset",
            "severity": "high" if abs(motion_lag_ms) >= 280.0 else "medium",
            "delta": round(motion_lag_ms, 1),
            "suggestion_ar": f"إيقاع النسخة {direction} بمقدار {abs(motion_lag_ms):.0f}ms مقارنة بالمرجع — {action} بنفس المقدار.",
        })

    cand_windows: list[tuple[float, dict[str, Any]]] = []
    for start in range(0, n, win):
        end = min(n, start + win)
        if end - start < 2:
            continue
        r_act = sum(ra[start:end]) / (end - start)
        c_act = sum(ca[start:end]) / (end - start)
        r_lum = sum(rl[start:end]) / (end - start)
        c_lum = sum(cl[start:end]) / (end - start)
        t_mid = round(((start + end) * 0.5) / sample_fps, 2)

        act_gap = r_act - c_act
        lum_gap = abs(r_lum - c_lum)
        if abs(act_gap) >= 0.32:
            kind = "missing_motion_burst" if act_gap > 0 else "extra_motion_burst"
            msg = (
                f"عند {t_mid:.1f}ث المرجع فيه حركة/انتقال قوي لكن النسخة هادئة — أضف قطع أو زوم أو حركة نص."
                if act_gap > 0
                else f"عند {t_mid:.1f}ث النسخة فيها حركة زائدة بينما المرجع ثابت — هدّئ الحركة لاحترام الإيقاع."
            )
            cand_windows.append((abs(act_gap), {
                "t_sec": t_mid,
                "kind": kind,
                "severity": "high" if abs(act_gap) >= 0.50 else "medium",
                "ref_activity": round(r_act, 3),
                "clone_activity": round(c_act, 3),
                "suggestion_ar": msg,
            }))
        elif lum_gap >= 0.28:
            cand_windows.append((lum_gap * 0.9, {
                "t_sec": t_mid,
                "kind": "brightness_arc_mismatch",
                "severity": "medium",
                "ref_luma": round(r_lum, 3),
                "clone_luma": round(c_lum, 3),
                "suggestion_ar": f"عند {t_mid:.1f}ث فرق إضاءة واضح بين المرجع ({r_lum:.2f}) والنسخة ({c_lum:.2f}) — طابق انتقال السطوع/الظلام.",
            }))

    # Also check audio/SFX gaps when both have audio
    if ref_aud.get("has_audio") and clone_aud.get("has_audio"):
        ron = ref_aud["onset_norm"]
        con = clone_aud["onset_norm"]
        na = min(len(ron), len(con))
        for start in range(0, na, 10):
            end = min(na, start + 10)
            if end - start < 2:
                continue
            r_pk = max(ron[start:end])
            c_pk = max(con[start:end])
            if r_pk >= 0.65 and c_pk <= 0.18:
                t_a = round((start + ron[start:end].index(r_pk)) * (ref_aud["hop_ms"] / 1000.0), 2)
                cand_windows.append((r_pk - c_pk, {
                    "t_sec": t_a,
                    "kind": "missing_sfx_hit",
                    "severity": "medium",
                    "suggestion_ar": f"عند {t_a:.1f}ث يوجد مؤثر صوتي/ضربة واضحة في المرجع وغير موجودة في النسخة — أضف SFX متزامن هنا.",
                }))

    cand_windows.sort(key=lambda x: x[0], reverse=True)
    for _, d in cand_windows[:4]:
        drifts.append(d)
    return drifts[:5]


def compare_reference_vs_clone(
    reference_path: str | Path,
    clone_path: str | Path,
    *,
    data_dir: str | Path,
    ref_id: str | None = None,
    sample_fps: float = DEFAULT_SAMPLE_FPS,
    max_lag_sec: float = DEFAULT_MAX_LAG_SEC,
    sheet_frames: int = 8,
) -> dict[str, Any]:
    """Run full closed-loop Reference-vs-Clone motion, audio/SFX, tone & visual parity proof."""
    t0 = time.monotonic()
    ref_p = Path(reference_path).expanduser().resolve()
    clone_p = Path(clone_path).expanduser().resolve()
    if not ref_p.is_file():
        raise FileNotFoundError(f"Reference video not found: {ref_p}")
    if not clone_p.is_file():
        raise FileNotFoundError(f"Clone video not found: {clone_p}")

    ddir = Path(data_dir).expanduser().resolve()
    safe_ref_id = re.sub(r"[^a-zA-Z0-9_-]", "", str(ref_id or ""))[:64]
    if safe_ref_id:
        out_dir = ddir / ".render-cache" / "reference-gateway" / safe_ref_id
    else:
        digest = hashlib.sha256(f"{ref_p}:{clone_p}:{clone_p.stat().st_mtime_ns}".encode("utf-8")).hexdigest()[:12]
        out_dir = ddir / ".render-cache" / "motion-parity" / f"parity-{digest}"
    out_dir.mkdir(parents=True, exist_ok=True)

    ref_curve = extract_motion_curve(ref_p, sample_fps=sample_fps)
    clone_curve = extract_motion_curve(clone_p, sample_fps=sample_fps)
    ref_aud = extract_audio_envelope(ref_p, hop_ms=100.0)
    clone_aud = extract_audio_envelope(clone_p, hop_ms=100.0)

    step_ms = 1000.0 / sample_fps
    motion_xcorr = _cross_correlate_lag(ref_curve["activity_norm"], clone_curve["activity_norm"], step_ms, max_lag_sec)

    # Luminance trajectory similarity (normalized + absolute delta blend)
    rl, cl = ref_curve["luma"], clone_curve["luma"]
    n_lum = min(len(rl), len(cl))
    if n_lum > 0:
        lum_mae = sum(abs(rl[i] - cl[i]) for i in range(n_lum)) / n_lum
        lum_cos = _cosine_sim(rl[:n_lum], cl[:n_lum])
        luma_parity = max(0.0, min(1.0, 0.55 * (1.0 - lum_mae * 1.4) + 0.45 * lum_cos))
    else:
        luma_parity = 0.5

    # Audio / SFX alignment (RMS + onset blend)
    if ref_aud.get("has_audio") and clone_aud.get("has_audio"):
        rms_xcorr = _cross_correlate_lag(ref_aud["rms_norm"], clone_aud["rms_norm"], 100.0, max_lag_sec)
        on_xcorr = _cross_correlate_lag(ref_aud["onset_norm"], clone_aud["onset_norm"], 100.0, max_lag_sec)
        audio_sync = 0.55 * rms_xcorr["best_sim"] + 0.45 * on_xcorr["best_sim"]
        audio_lag_ms = round(0.5 * rms_xcorr["lag_ms"] + 0.5 * on_xcorr["lag_ms"], 1)
        audio_available = True
    else:
        audio_sync = 0.0
        audio_lag_ms = 0.0
        audio_available = False

    # Duration & pacing match
    ref_dur = max(0.1, float(ref_curve["video"]["duration"]))
    clone_dur = max(0.1, float(clone_curve["video"]["duration"]))
    overlap_dur = min(ref_dur, clone_dur)
    dur_ratio = min(ref_dur, clone_dur) / max(ref_dur, clone_dur)

    # 3-row visual proof sheet across overlap window
    n_cols = max(4, min(12, int(sheet_frames)))
    sample_ts = [
        round(min(max(0.05, overlap_dur - 0.12), (i + 0.5) * (overlap_dur / n_cols)), 3)
        for i in range(n_cols)
    ]

    rhythm_pct = round(motion_xcorr["best_sim"] * 100.0, 1)
    zero_lag_rhythm_pct = round(motion_xcorr["zero_lag_sim"] * 100.0, 1)
    audio_pct = round(audio_sync * 100.0, 1) if audio_available else None
    luma_pct = round(luma_parity * 100.0, 1)

    diff_sheet_path = out_dir / "parity_diff_sheet.png"
    struct_sim, frame_scores = _render_parity_sheet(
        ref_p,
        clone_p,
        sample_ts,
        header_line=f"Sadeq Studio Motion Parity Proof · {ref_p.stem} vs {clone_p.stem}",
        sub_line=(
            f"Rhythm {rhythm_pct:.0f}% (Lag {motion_xcorr['lag_ms']:+.0f}ms) | "
            f"Audio/SFX {f'{audio_pct:.0f}%' if audio_pct is not None else 'N/A'} | "
            f"Tone Arc {luma_pct:.0f}% | Dur {ref_dur:.1f}s vs {clone_dur:.1f}s"
        ),
        out_png=diff_sheet_path,
    )
    struct_pct = round(struct_sim * 100.0, 1)

    # Overall weighted parity score (0..100) with smooth timing lag penalty > 150ms
    if audio_available:
        raw_overall = 0.35 * rhythm_pct + 0.25 * (audio_pct or 0.0) + 0.20 * luma_pct + 0.20 * struct_pct
    else:
        raw_overall = 0.45 * rhythm_pct + 0.28 * luma_pct + 0.27 * struct_pct
    lag_penalty = max(0.0, (abs(motion_xcorr["lag_ms"]) - 150.0) * 0.025)
    overall_score = round(max(0.0, min(100.0, raw_overall - lag_penalty)), 1)
    verdict = "pass" if overall_score >= 76.0 else ("iterate" if overall_score >= 54.0 else "needs_rework")

    drifts = _pinpoint_drifts(ref_curve, clone_curve, ref_aud, clone_aud, sample_fps, motion_xcorr["lag_ms"])

    verdict_ar = {
        "pass": "مطابق بدرجة عالية وجاهز للتسليم",
        "iterate": "قريب من المرجع — يحتاج تعديلات توقيت/حركة دقيقة",
        "needs_rework": "فجوة واضحة عن إيقاع المرجع — راجع نقاط الانحراف",
    }[verdict]
    audio_line = (
        f"تزامن الصوت والـ SFX: {audio_pct:.0f}% (فرق التوقيت {audio_lag_ms:+.0f}ms)."
        if audio_available
        else "مقارنة الصوت غير متوفرة (أحد الملفين بلا صوت)."
    )
    summary_ar = (
        f"نتيجة فحص التطابق (Closed-Loop Motion Parity): {overall_score:.1f}% — {verdict_ar}.\n"
        f"• تطابق إيقاع الحركة: {rhythm_pct:.1f}% (إزاحة التوقيت {motion_xcorr['lag_ms']:+.0f}ms · عند الصفر {zero_lag_rhythm_pct:.1f}%).\n"
        f"• {audio_line}\n"
        f"• تطابق منحنى الإضاءة والجو: {luma_pct:.1f}% · تطابق التكوين الضبابي: {struct_pct:.1f}%.\n"
        f"• طابع الحركة الغالب: المرجع `{ref_curve['dominant_easing']}` ({ref_curve['burst_count']} دفعة) مقابل النسخة `{clone_curve['dominant_easing']}` ({clone_curve['burst_count']} دفعة)."
    )

    result: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "created_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "elapsed_sec": round(time.monotonic() - t0, 3),
        "ref_id": safe_ref_id or None,
        "run_id": out_dir.name,
        "verdict": verdict,
        "passed": verdict == "pass",
        "scores": {
            "overall_parity_pct": overall_score,
            "motion_rhythm_pct": rhythm_pct,
            "zero_lag_rhythm_pct": zero_lag_rhythm_pct,
            "motion_timing_lag_ms": motion_xcorr["lag_ms"],
            "audio_sync_pct": audio_pct,
            "audio_timing_lag_ms": audio_lag_ms if audio_available else None,
            "luma_arc_parity_pct": luma_pct,
            "blurred_structure_pct": struct_pct,
            "duration_ratio": round(dur_ratio, 3),
        },
        "reference": {
            "path": str(ref_p),
            "duration": ref_dur,
            "burst_count": ref_curve["burst_count"],
            "dominant_easing": ref_curve["dominant_easing"],
            "easing_counts": ref_curve["easing_counts"],
            "hold_ratio": ref_curve["hold_ratio"],
            "bursts": ref_curve["bursts"][:20],
        },
        "clone": {
            "path": str(clone_p),
            "duration": clone_dur,
            "burst_count": clone_curve["burst_count"],
            "dominant_easing": clone_curve["dominant_easing"],
            "easing_counts": clone_curve["easing_counts"],
            "hold_ratio": clone_curve["hold_ratio"],
            "bursts": clone_curve["bursts"][:20],
        },
        "frame_scores": frame_scores,
        "drifts": drifts,
        "diff_sheet_path": str(diff_sheet_path) if diff_sheet_path.is_file() else None,
        "report_path": str(out_dir / "parity_report.json"),
        "summary_ar": summary_ar,
    }
    _atomic_write_text(out_dir / "parity_report.json", json.dumps(result, ensure_ascii=False, indent=2))
    return result


def extract_adaptive_window(
    video_path: str | Path,
    *,
    center_sec: float,
    data_dir: str | Path,
    window_sec: float = 2.0,
    fps: float = 4.0,
    label: str | None = None,
) -> dict[str, Any]:
    """Extract a focused high-FPS frame strip ONLY around a target second (adaptive inspection).

    Keeps source media strictly read-only and saves the labeled strip PNG inside
    `<data_dir>/.render-cache/motion-parity/window-<hash>/adaptive_window.png`.
    """
    src = Path(video_path).expanduser().resolve()
    if not src.is_file():
        raise FileNotFoundError(f"Video not found: {src}")
    meta = _probe_video(src)
    dur = max(0.2, float(meta["duration"]))
    win = max(0.4, min(6.0, float(window_sec)))
    eff_fps = max(1.0, min(8.0, float(fps)))
    c_sec = max(0.0, min(dur, float(center_sec)))
    t_start = max(0.0, c_sec - win / 2.0)
    t_end = min(dur, max(t_start + 0.2, c_sec + win / 2.0))
    span = max(0.1, t_end - t_start)
    n_frames = max(3, min(12, int(round(span * eff_fps)) + 1))
    timestamps = [
        round(min(dur - 0.04, t_start + (i / max(1, n_frames - 1)) * span), 3)
        for i in range(n_frames)
    ]

    ddir = Path(data_dir).expanduser().resolve()
    digest = hashlib.sha256(f"{src}:{t_start:.3f}:{t_end:.3f}:{n_frames}".encode("utf-8")).hexdigest()[:12]
    run_id = f"window-{digest}"
    out_dir = ddir / ".render-cache" / "motion-parity" / run_id
    out_dir.mkdir(parents=True, exist_ok=True)
    out_png = out_dir / "adaptive_window.png"

    if Image is not None:
        tile_w, tile_h = 180, 320
        pad = 8
        hdr_h = 62
        cols = min(6, n_frames)
        rows = math.ceil(n_frames / cols)
        cw = pad + cols * (tile_w + pad)
        ch = hdr_h + pad + rows * (tile_h + pad)
        canvas = Image.new("RGB", (cw, ch), (15, 17, 23))
        draw = ImageDraw.Draw(canvas)
        try:
            f_hdr = ImageFont.truetype("/System/Library/Fonts/Helvetica.ttc", 20)
            f_sub = ImageFont.truetype("/System/Library/Fonts/Helvetica.ttc", 13)
        except Exception:
            f_hdr = f_sub = ImageFont.load_default()
        title = label or f"Adaptive Window · {src.stem}"
        draw.rectangle([0, 0, cw, hdr_h - 4], fill=(22, 25, 34))
        draw.text((14, 10), title, fill=(244, 246, 252), font=f_hdr)
        draw.text((14, 36), f"Center {c_sec:.2f}s | Range {t_start:.2f}s-{t_end:.2f}s | {n_frames} frames @ {eff_fps:.1f}fps", fill=(168, 178, 198), font=f_sub)
        for idx, ts in enumerate(timestamps):
            r = idx // cols
            c = idx % cols
            x0 = pad + c * (tile_w + pad)
            y0 = hdr_h + pad + r * (tile_h + pad)
            frame = _extract_rgb_frame_pil(src, ts, tile_w, tile_h)
            if frame is not None:
                canvas.paste(frame, (x0, y0))
            is_center = abs(ts - c_sec) <= (span / max(1, n_frames))
            border_c = (248, 196, 86) if is_center else (46, 52, 68)
            draw.rectangle([x0, y0, x0 + tile_w - 1, y0 + tile_h - 1], outline=border_c, width=2 if is_center else 1)
            draw.rectangle([x0 + 4, y0 + 4, x0 + 70, y0 + 24], fill=(12, 14, 20))
            draw.text((x0 + 9, y0 + 7), f"{ts:.2f}s", fill=(248, 196, 86) if is_center else (235, 240, 250), font=f_sub)
        _atomic_save_png(canvas, out_png)

    return {
        "schema_version": SCHEMA_VERSION,
        "run_id": run_id,
        "video": meta,
        "center_sec": round(c_sec, 3),
        "start_sec": round(t_start, 3),
        "end_sec": round(t_end, 3),
        "fps": eff_fps,
        "frame_count": len(timestamps),
        "timestamps": timestamps,
        "strip_path": str(out_png) if out_png.is_file() else None,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Sadeq Studio Closed-Loop Reference-vs-Clone Motion & Audio Parity Verifier")
    ap.add_argument("reference", help="Reference video path (read-only)")
    ap.add_argument("clone", nargs="?", default=None, help="Rendered Sadeq Studio clone/export video path (read-only)")
    ap.add_argument("--data-dir", required=True, help="Sadeq Studio local data directory")
    ap.add_argument("--ref-id", default=None, help="Optional reference gateway ref_id")
    ap.add_argument("--fps", type=float, default=DEFAULT_SAMPLE_FPS, help="Motion curve sample fps (default 10)")
    ap.add_argument("--frames", type=int, default=8, help="Frames in 3-row visual diff sheet (4-12)")
    ap.add_argument("--inspect-at", type=float, default=None, help="Extract focused adaptive frame window around this second on reference")
    ap.add_argument("--window", type=float, default=2.0, help="Adaptive window span in seconds (default 2.0)")
    ap.add_argument("--json", action="store_true", help="Print full JSON report")
    args = ap.parse_args(argv)

    if args.inspect_at is not None and not args.clone:
        res = extract_adaptive_window(
            args.reference,
            center_sec=args.inspect_at,
            data_dir=args.data_dir,
            window_sec=args.window,
            fps=min(8.0, max(1.0, args.fps if args.fps != DEFAULT_SAMPLE_FPS else 4.0)),
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0
    if not args.clone:
        ap.error("clone video path is required unless --inspect-at is supplied")

    res = compare_reference_vs_clone(
        args.reference,
        args.clone,
        data_dir=args.data_dir,
        ref_id=args.ref_id,
        sample_fps=args.fps,
        sheet_frames=args.frames,
    )
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        print(res["summary_ar"])
        print("Diff Sheet:", res.get("diff_sheet_path"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
