"""Original Reference Video Style Extractor for Sadeq Studio.

Analyzes a local reference video (strictly read-only!) to measure its real
editing rhythm, color contrast & mood, color temperature bias, and camera
motion energy, generates a labeled visual reference contact sheet PNG, and
synthesizes a valid, guardrail-compliant Sadeq Studio custom Style Pack JSON
persisted strictly inside `<data_dir>/style-packs/<pack_id>.json`.

Design rules (AGENTS.md):
- 100% original standalone Python + local FFmpeg 8.1 / ffprobe + Pillow.
- Source media is strictly read-only; all temporary artifacts and contact
  sheets live exclusively under `<data_dir>/.render-cache/style-extract/<slug>/`.
- Never fabricates speech, transcripts, or commercial claims.
- Preserves Sadeq Studio chest caption safe zone (y = 56..70%, x < 85%),
  Arabic typography craft (1.10x optical scale, 1.42 line-height, whole-word
  isolation), and client brand color precedence (`respect_brand_memory=True`).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import shutil
import statistics
import subprocess
import tempfile
import urllib.parse
from pathlib import Path
from typing import Any

from PIL import Image, ImageChops, ImageDraw, ImageFont

import style_packs
import typography

_SCDET_RE = re.compile(
    r'lavfi\.scd\.score:\s*([0-9]+(?:\.[0-9]+)?)\s*,\s*lavfi\.scd\.time:\s*([0-9]+(?:\.[0-9]+)?)'
)
_ARABIC_CHAR_RE = re.compile(r'[\u0600-\u06FF]')

_FORBIDDEN_DOWNLOAD_FLAGS = (
    '--cookies',
    '--cookies-from-browser',
    '--username',
    '--password',
    '--netrc',
    '--twofactor',
    '--video-password',
    '--impersonate',
)

_GATED_ERROR_TOKENS = (
    'sign in',
    'login',
    'log in',
    'private video',
    'members-only',
    'members only',
    'cookies',
    'confirm your age',
    'age-restricted',
    'captcha',
    'bot',
    'http error 401',
    'http error 403',
    '403 forbidden',
    '401 unauthorized',
    'authentication',
)


def _find_binary(name: str, env_override: str | None = None) -> str:
    if env_override and os.environ.get(env_override):
        candidate = os.environ[env_override]
        if os.path.isfile(candidate):
            return candidate
    found = shutil.which(name)
    if not found:
        raise RuntimeError(f'Required local tool {name!r} was not found on PATH')
    return found


def _rgb_to_hex(rgb: tuple[int, int, int] | list[int]) -> str:
    r = max(0, min(255, int(round(rgb[0]))))
    g = max(0, min(255, int(round(rgb[1]))))
    b = max(0, min(255, int(round(rgb[2]))))
    return f'#{r:02X}{g:02X}{b:02X}'


def _parse_fps(raw_rate: Any) -> float:
    if isinstance(raw_rate, (int, float)) and raw_rate > 0:
        return float(raw_rate)
    if isinstance(raw_rate, str) and '/' in raw_rate:
        num_s, den_s = raw_rate.split('/', 1)
        try:
            num, den = float(num_s), float(den_s)
            if den > 0 and num > 0:
                return num / den
        except ValueError:
            pass
    elif isinstance(raw_rate, str):
        try:
            val = float(raw_rate)
            if val > 0:
                return val
        except ValueError:
            pass
    return 30.0


def _probe_video(video_path: Path) -> dict[str, Any]:
    """Read-only ffprobe inspection returning duration, dimensions, fps, codec."""
    ffprobe = _find_binary('ffprobe', 'SADEQ_FFPROBE')
    cmd = [
        ffprobe,
        '-v', 'error',
        '-show_entries', 'format=duration:stream=codec_type,codec_name,width,height,avg_frame_rate,r_frame_rate,duration',
        '-of', 'json',
        str(video_path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    if proc.returncode != 0:
        raise ValueError(f'Failed to probe reference video {video_path.name}: {proc.stderr.strip()[:300]}')

    try:
        info = json.loads(proc.stdout or '{}')
    except json.JSONDecodeError as exc:
        raise ValueError(f'Invalid ffprobe JSON for {video_path.name}') from exc

    streams = info.get('streams') or []
    v_stream = next((s for s in streams if s.get('codec_type') == 'video'), None)
    if not v_stream:
        raise ValueError(f'No video stream found in {video_path.name}')

    has_audio = any(s.get('codec_type') == 'audio' for s in streams)
    width = int(v_stream.get('width') or 0)
    height = int(v_stream.get('height') or 0)
    if width <= 0 or height <= 0:
        raise ValueError(f'Invalid video dimensions ({width}x{height}) in {video_path.name}')

    dur_raw = (info.get('format') or {}).get('duration') or v_stream.get('duration')
    try:
        duration = float(dur_raw)
    except (TypeError, ValueError):
        duration = 0.0
    if not math.isfinite(duration) or duration <= 0.0:
        raise ValueError(f'Invalid or zero duration in reference video {video_path.name}')

    fps = _parse_fps(v_stream.get('avg_frame_rate') or v_stream.get('r_frame_rate'))
    if not (1.0 <= fps <= 240.0):
        fps = 30.0

    return {
        'duration': round(duration, 3),
        'width': width,
        'height': height,
        'fps': round(fps, 3),
        'codec': str(v_stream.get('codec_name') or 'unknown'),
        'has_audio': has_audio,
        'orientation': 'portrait' if height > width else ('square' if height == width else 'landscape'),
    }


def _detect_scene_cuts(video_path: Path, duration: float, threshold: float = 12.0) -> dict[str, Any]:
    """Measure scene cuts and shot cadence using FFmpeg `scdet=t=<threshold>`."""
    ffmpeg = _find_binary('ffmpeg', 'SADEQ_FFMPEG')
    cmd = [
        ffmpeg,
        '-hide_banner',
        '-nostats',
        '-loglevel', 'info',
        '-i', str(video_path),
        '-vf', f'scdet=t={threshold:g}',
        '-an',
        '-f', 'null',
        '-',
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    if proc.returncode != 0:
        raise RuntimeError(f'FFmpeg scdet failed on {video_path.name}: {proc.stderr.strip()[-300:]}')

    raw_cuts: list[tuple[float, float]] = []
    for match in _SCDET_RE.finditer(proc.stderr or ''):
        score = float(match.group(1))
        ts = float(match.group(2))
        if score >= threshold and 0.08 < ts < max(0.09, duration - 0.08):
            raw_cuts.append((ts, score))

    raw_cuts.sort(key=lambda item: item[0])
    # Deduplicate adjacent cut detections within 0.15s
    deduped: list[float] = []
    for ts, _score in raw_cuts:
        if not deduped or (ts - deduped[-1]) >= 0.15:
            deduped.append(round(ts, 3))

    edges = [0.0] + deduped + [duration]
    shot_durations = [round(b - a, 3) for a, b in zip(edges, edges[1:]) if (b - a) > 0.05]
    if not shot_durations:
        shot_durations = [round(duration, 3)]

    median_shot = round(float(statistics.median(shot_durations)), 3)
    mean_shot = round(float(statistics.mean(shot_durations)), 3)
    cuts_count = len(deduped)
    cuts_per_10s = round((cuts_count / max(duration, 0.1)) * 10.0, 2)

    if median_shot < 1.8:
        pacing_profile = 'high_energy'
    elif median_shot <= 3.5:
        pacing_profile = 'editorial'
    else:
        pacing_profile = 'calm_story'

    return {
        'cuts_count': cuts_count,
        'cuts_per_10s': cuts_per_10s,
        'cuts_timestamps': deduped,
        'shot_durations_sec': shot_durations,
        'median_shot_sec': median_shot,
        'mean_shot_sec': mean_shot,
        'pacing_profile': pacing_profile,
        'scdet_threshold': threshold,
    }


def _compute_sample_dimensions(width: int, height: int, max_side: int = 360) -> tuple[int, int]:
    scale = min(1.0, max_side / float(max(width, height)))
    out_w = max(64, int(round(width * scale / 2.0)) * 2)
    out_h = max(64, int(round(height * scale / 2.0)) * 2)
    return out_w, out_h


def _choose_sample_timestamps(
    duration: float,
    cuts: list[float],
    max_sample_frames: int,
) -> list[float]:
    count = max(4, min(12, int(max_sample_frames)))
    if duration <= 0.4:
        return [round(duration * (i + 0.5) / count, 3) for i in range(count)]

    start_t = min(duration * 0.06, 0.4)
    end_t = max(start_t + 0.05, duration - min(duration * 0.06, 0.4))
    span = max(0.01, end_t - start_t)
    raw = [start_t + span * (i / max(1, count - 1)) for i in range(count)]

    # Gently nudge timestamps away from cut boundaries so contact sheet frames stay crisp
    adjusted: list[float] = []
    for t in raw:
        cand = t
        for cut_t in cuts:
            if abs(cand - cut_t) < 0.12:
                shifted = cut_t + 0.16 if cut_t + 0.16 < end_t else max(start_t, cut_t - 0.16)
                cand = shifted
                break
        cand = max(0.0, min(max(0.0, duration - 0.05), cand))
        adjusted.append(round(cand, 3))
    return adjusted


def _extract_burst_rgb_frames(
    video_path: Path,
    timestamp: float,
    width: int,
    height: int,
    frame_count: int = 4,
) -> list[Image.Image]:
    """Pipe `frame_count` consecutive RGB24 frames starting at `timestamp` via FFmpeg."""
    ffmpeg = _find_binary('ffmpeg', 'SADEQ_FFMPEG')
    cmd = [
        ffmpeg,
        '-hide_banner',
        '-loglevel', 'error',
        '-ss', f'{max(0.0, timestamp):.3f}',
        '-i', str(video_path),
        '-frames:v', str(max(1, int(frame_count))),
        '-vf', f'scale={width}:{height}:flags=bicubic',
        '-f', 'rawvideo',
        '-pix_fmt', 'rgb24',
        'pipe:1',
    ]
    proc = subprocess.run(cmd, capture_output=True, timeout=30)
    if proc.returncode != 0 or not proc.stdout:
        return []

    frame_bytes = width * height * 3
    if frame_bytes <= 0:
        return []
    n_frames = len(proc.stdout) // frame_bytes
    images: list[Image.Image] = []
    for i in range(n_frames):
        chunk = proc.stdout[i * frame_bytes:(i + 1) * frame_bytes]
        if len(chunk) == frame_bytes:
            images.append(Image.frombytes('RGB', (width, height), chunk))
    return images


def _percentile_from_histogram(hist: list[int], pct: float) -> int:
    total = sum(hist)
    if total <= 0:
        return 0
    target = max(0.0, min(1.0, pct / 100.0)) * total
    acc = 0
    for idx, count in enumerate(hist):
        acc += count
        if acc >= target:
            return idx
    return 255


def _mean_from_histogram(hist: list[int]) -> float:
    total = sum(hist)
    if total <= 0:
        return 0.0
    return sum(i * c for i, c in enumerate(hist)) / float(total)


def _analyze_color_contrast_mood(frames: list[Image.Image]) -> dict[str, Any]:
    """Compute black floor (p5), white point (p95), surface, vivid accent, mood, and temp bias."""
    if not frames:
        raise ValueError('No video frames were sampled for color analysis')

    hist_r = [0] * 256
    hist_g = [0] * 256
    hist_b = [0] * 256
    hist_luma = [0] * 256

    # Quantized surface buckets: (r//16, g//16, b//16) -> [count, sum_r, sum_g, sum_b]
    surface_buckets: dict[tuple[int, int, int], list[int]] = {}
    # Vivid hue buckets (24 bins of 15 deg): bin -> [weight_sum, wr, wg, wb]
    vivid_buckets: dict[int, list[float]] = {}

    mid_rb_sum = 0.0
    mid_rb_count = 0
    all_rb_sum = 0.0
    all_rb_count = 0

    for img in frames:
        rgb_hist = img.histogram()
        if len(rgb_hist) == 768:
            for i in range(256):
                hist_r[i] += rgb_hist[i]
                hist_g[i] += rgb_hist[256 + i]
                hist_b[i] += rgb_hist[512 + i]
        l_hist = img.convert('L').histogram()
        for i in range(min(256, len(l_hist))):
            hist_luma[i] += l_hist[i]

        small = img.resize((48, 48), Image.Resampling.BILINEAR)
        raw = small.tobytes()
        r_bytes = raw[0::3]
        g_bytes = raw[1::3]
        b_bytes = raw[2::3]

        for r, g, b in zip(r_bytes, g_bytes, b_bytes):
            key = (r >> 4, g >> 4, b >> 4)
            bucket = surface_buckets.get(key)
            if bucket is None:
                surface_buckets[key] = [1, r, g, b]
            else:
                bucket[0] += 1
                bucket[1] += r
                bucket[2] += g
                bucket[3] += b

            luma = 0.2126 * r + 0.7152 * g + 0.0722 * b
            diff_rb = (r - b) / 255.0
            all_rb_sum += diff_rb
            all_rb_count += 1
            if 35.0 <= luma <= 220.0:
                mid_rb_sum += diff_rb
                mid_rb_count += 1

            mx = r if r >= g and r >= b else (g if g >= b else b)
            mn = r if r <= g and r <= b else (g if g <= b else b)
            delta = mx - mn
            if mx > 0 and delta > 0:
                sat = delta / float(mx)
                val = mx / 255.0
                # Filter out near-grays, dark shadow fills, and near-white highlights
                if sat >= 0.30 and 0.30 <= val <= 0.99 and not (val > 0.96 and sat < 0.35):
                    if mx == r:
                        hue = ((g - b) / float(delta)) % 6.0
                    elif mx == g:
                        hue = ((b - r) / float(delta)) + 2.0
                    else:
                        hue = ((r - g) / float(delta)) + 4.0
                    hue_bin = int(hue * 4.0) % 24
                    # Weight strongly toward luminous saturated accents over dark tinted backgrounds
                    weight = (sat ** 1.6) * (val ** 1.8)
                    vb = vivid_buckets.get(hue_bin)
                    if vb is None:
                        vivid_buckets[hue_bin] = [weight, weight * r, weight * g, weight * b]
                    else:
                        vb[0] += weight
                        vb[1] += weight * r
                        vb[2] += weight * g
                        vb[3] += weight * b

    p5_rgb = [
        _percentile_from_histogram(hist_r, 5.0),
        _percentile_from_histogram(hist_g, 5.0),
        _percentile_from_histogram(hist_b, 5.0),
    ]
    p95_rgb = [
        _percentile_from_histogram(hist_r, 95.0),
        _percentile_from_histogram(hist_g, 95.0),
        _percentile_from_histogram(hist_b, 95.0),
    ]
    p5_luma = _percentile_from_histogram(hist_luma, 5.0)
    p95_luma = _percentile_from_histogram(hist_luma, 95.0)
    mean_luma = round(_mean_from_histogram(hist_luma) / 255.0, 4)
    median_luma = round(_percentile_from_histogram(hist_luma, 50.0) / 255.0, 4)
    contrast_span = round(max(0.0, (p95_luma - p5_luma) / 255.0), 4)

    # Dominant background/surface color
    if surface_buckets:
        top_bucket = max(surface_buckets.values(), key=lambda b: b[0])
        surface_rgb = [
            int(round(top_bucket[1] / top_bucket[0])),
            int(round(top_bucket[2] / top_bucket[0])),
            int(round(top_bucket[3] / top_bucket[0])),
        ]
    else:
        surface_rgb = [22, 22, 24]
    surface_hex = _rgb_to_hex(surface_rgb)

    # Brightness / Mood classification
    if mean_luma < 0.36:
        mood = 'dark_luxury'
    elif mean_luma > 0.62:
        mood = 'bright_editorial'
    else:
        mood = 'warm_neutral'

    # Warm / cool color temperature bias
    temp_bias = round(
        (mid_rb_sum / mid_rb_count) if mid_rb_count >= 64 else (all_rb_sum / max(1, all_rb_count)),
        4,
    )
    if temp_bias > 0.035:
        color_temp = 'warm'
    elif temp_bias < -0.035:
        color_temp = 'cool'
    else:
        color_temp = 'neutral'

    # Vivid accent candidate (preferring saturated chromatic hues over near-grays)
    if vivid_buckets:
        sorted_vivid = sorted(vivid_buckets.items(), key=lambda kv: kv[1][0], reverse=True)
        chosen = sorted_vivid[0][1]
        # If the dominant background itself is strongly saturated and shares the top bin,
        # prefer a distinct secondary vivid color when it has meaningful presence.
        s_mx = max(surface_rgb)
        s_mn = min(surface_rgb)
        if s_mx > 0 and (s_mx - s_mn) / float(s_mx) >= 0.35 and len(sorted_vivid) >= 2:
            s_delta = s_mx - s_mn
            if s_mx == surface_rgb[0]:
                s_hue = ((surface_rgb[1] - surface_rgb[2]) / float(s_delta)) % 6.0
            elif s_mx == surface_rgb[1]:
                s_hue = ((surface_rgb[2] - surface_rgb[0]) / float(s_delta)) + 2.0
            else:
                s_hue = ((surface_rgb[0] - surface_rgb[1]) / float(s_delta)) + 4.0
            s_bin = int(s_hue * 4.0) % 24
            top_bin = sorted_vivid[0][0]
            if abs(top_bin - s_bin) <= 1 or abs(top_bin - s_bin) >= 23:
                for cand_bin, cand_stats in sorted_vivid[1:]:
                    dist = min(abs(cand_bin - s_bin), 24 - abs(cand_bin - s_bin))
                    if dist >= 3 and cand_stats[0] >= sorted_vivid[0][1][0] * 0.22:
                        chosen = cand_stats
                        break
        accent_rgb = [
            int(round(chosen[1] / chosen[0])),
            int(round(chosen[2] / chosen[0])),
            int(round(chosen[3] / chosen[0])),
        ]
        accent_vivid = True
    else:
        accent_rgb = [214, 209, 199] if mood != 'bright_editorial' else [58, 56, 53]
        accent_vivid = False
    accent_hex = _rgb_to_hex(accent_rgb)

    return {
        'p5_rgb': p5_rgb,
        'p5_hex': _rgb_to_hex(p5_rgb),
        'p95_rgb': p95_rgb,
        'p95_hex': _rgb_to_hex(p95_rgb),
        'dominant_surface_rgb': surface_rgb,
        'dominant_surface_hex': surface_hex,
        'accent_rgb': accent_rgb,
        'accent_hex': accent_hex,
        'accent_vivid': accent_vivid,
        'mean_luma': mean_luma,
        'median_luma': median_luma,
        'contrast_span': contrast_span,
        'mood': mood,
        'color_temp_bias': temp_bias,
        'color_temp': color_temp,
    }


def _measure_motion_energy(frame_pairs: list[tuple[Image.Image, Image.Image]]) -> dict[str, Any]:
    """Measure mean inter-frame luminance delta across in-shot sampled pairs."""
    deltas: list[float] = []
    for img_a, img_b in frame_pairs:
        a_l = img_a.resize((96, 54), Image.Resampling.BILINEAR).convert('L')
        b_l = img_b.resize((96, 54), Image.Resampling.BILINEAR).convert('L')
        diff_hist = ImageChops.difference(a_l, b_l).histogram()
        mean_delta = _mean_from_histogram(diff_hist) / 255.0
        deltas.append(mean_delta)

    motion_energy = round(float(statistics.mean(deltas)), 4) if deltas else 0.0
    peak_motion = round(float(max(deltas)), 4) if deltas else 0.0

    if motion_energy < 0.025:
        motion_profile = 'subtle_drift'
        spring_preset = 'editorial_settle'
    elif motion_energy <= 0.085:
        motion_profile = 'punch_in'
        spring_preset = 'snappy_card'
    else:
        motion_profile = 'kinetic_snappy'
        spring_preset = 'kinetic_pop'

    return {
        'motion_energy': motion_energy,
        'peak_motion_energy': peak_motion,
        'pairs_measured': len(deltas),
        'motion_profile': motion_profile,
        'spring_preset': spring_preset,
    }


def _load_contact_sheet_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for family in ('Montserrat', 'Poppins', 'Alexandria', 'Arial'):
        try:
            res = typography.resolve_font(family, weight=600)
            path = res.get('path')
            if path and Path(path).is_file():
                return ImageFont.truetype(str(path), size=size)
        except Exception:
            continue
    return ImageFont.load_default()


def _build_contact_sheet(
    frames: list[tuple[float, Image.Image]],
    out_path: Path,
    *,
    title: str,
    pack_id: str,
    video_meta: dict[str, Any],
    cut_metrics: dict[str, Any],
    color_metrics: dict[str, Any],
    motion_metrics: dict[str, Any],
) -> Path:
    """Render a labeled 8..10-frame visual reference contact sheet PNG atomically."""
    if not frames:
        raise ValueError('Cannot build contact sheet with zero frames')

    n = len(frames)
    cols = 5 if n >= 8 else min(4, n)
    rows = int(math.ceil(n / float(cols)))

    sample_w, sample_h = frames[0][1].size
    cell_w = 240 if sample_w >= sample_h else 180
    scale = cell_w / float(sample_w)
    cell_h = max(96, int(round(sample_h * scale)))
    label_h = 26
    pad = 14
    header_h = 98

    canvas_w = pad + cols * (cell_w + pad)
    canvas_h = header_h + pad + rows * (cell_h + label_h + pad)

    canvas = Image.new('RGB', (canvas_w, canvas_h), (18, 20, 24))
    draw = ImageDraw.Draw(canvas)
    title_font = _load_contact_sheet_font(18)
    meta_font = _load_contact_sheet_font(12)
    badge_font = _load_contact_sheet_font(11)

    # Header bar
    draw.rectangle([0, 0, canvas_w, header_h], fill=(24, 27, 33))
    draw.line([(0, header_h - 1), (canvas_w, header_h - 1)], fill=(54, 58, 68), width=1)

    header_title = f'Sadeq Studio Reference DNA · {pack_id}'
    if title and title != pack_id:
        header_title = f'{title}  ({pack_id})'
    draw.text((pad, 12), header_title[:72], fill=(245, 243, 238), font=title_font)

    metrics_line = (
        f"Dur {video_meta['duration']:.1f}s ({video_meta['width']}x{video_meta['height']})  |  "
        f"Cuts {cut_metrics['cuts_count']} ({cut_metrics['cuts_per_10s']}/10s, med {cut_metrics['median_shot_sec']:.2f}s)  |  "
        f"Pacing: {cut_metrics['pacing_profile']}  |  Mood: {color_metrics['mood']} ({color_metrics['color_temp']})  |  "
        f"Motion: {motion_metrics['motion_profile']} ({motion_metrics['motion_energy']:.3f})"
    )
    draw.text((pad, 40), metrics_line[:130], fill=(192, 198, 208), font=meta_font)

    # Swatch bar (P5, Surface, Accent, P95)
    swatches = [
        ('P5', color_metrics['p5_rgb'], color_metrics['p5_hex']),
        ('SURF', color_metrics['dominant_surface_rgb'], color_metrics['dominant_surface_hex']),
        ('ACCENT', color_metrics['accent_rgb'], color_metrics['accent_hex']),
        ('P95', color_metrics['p95_rgb'], color_metrics['p95_hex']),
    ]
    sx = pad
    sy = 64
    for label, rgb, hx in swatches:
        draw.rectangle([sx, sy, sx + 18, sy + 18], fill=tuple(rgb), outline=(120, 126, 138), width=1)
        draw.text((sx + 24, sy + 2), f'{label} {hx}', fill=(224, 226, 232), font=badge_font)
        sx += 135

    cuts_set = cut_metrics.get('cuts_timestamps') or []
    for idx, (ts, img) in enumerate(frames):
        row_i = idx // cols
        col_i = idx % cols
        x0 = pad + col_i * (cell_w + pad)
        y0 = header_h + pad + row_i * (cell_h + label_h + pad)

        resized = img.resize((cell_w, cell_h), Image.Resampling.LANCZOS)
        canvas.paste(resized, (x0, y0))
        draw.rectangle([x0, y0, x0 + cell_w - 1, y0 + cell_h + label_h - 1], outline=(58, 63, 74), width=1)
        draw.rectangle([x0 + 1, y0 + cell_h, x0 + cell_w - 2, y0 + cell_h + label_h - 2], fill=(26, 29, 36))

        near_cut = any(abs(ts - c) <= 0.35 for c in cuts_set)
        tag = f'#{idx + 1:02d}  {ts:.2f}s' + ('  [CUT]' if near_cut else '')
        draw.text((x0 + 8, y0 + cell_h + 6), tag, fill=(235, 234, 230), font=badge_font)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            dir=str(out_path.parent),
            prefix='.contact_sheet.',
            suffix='.png',
            delete=False,
        ) as fh:
            tmp_path = fh.name
        canvas.save(tmp_path, format='PNG', optimize=True)
        os.replace(tmp_path, out_path)
        tmp_path = None
    finally:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
    return out_path


def _synthesize_style_pack(
    *,
    pack_id: str,
    name: str,
    video_path: Path,
    video_meta: dict[str, Any],
    cut_metrics: dict[str, Any],
    color_metrics: dict[str, Any],
    motion_metrics: dict[str, Any],
    contact_sheet_path: Path,
    respect_brand_memory: bool,
) -> dict[str, Any]:
    """Map measured visual & pacing metrics into a valid original Sadeq Studio Style Pack."""
    mood = color_metrics['mood']
    pacing = cut_metrics['pacing_profile']
    motion_profile = motion_metrics['motion_profile']
    color_temp = color_metrics['color_temp']

    has_arabic = bool(_ARABIC_CHAR_RE.search(name))
    name_ar = name if has_arabic else f'ستايل مرجعي · {name}'
    name_en = name if not has_arabic else f'Reference Style · {pack_id}'

    # Font chains chosen from Sadeq's verified locally installed Arabic + English fonts
    if mood == 'dark_luxury':
        font_chains = {
            'display': ['Kufam', 'Alexandria', 'Cairo', 'Hacen Beirut'],
            'caption': ['Cairo', 'Noto Sans Arabic', 'Alexandria', 'Hacen Beirut'],
            'emphasis': ['Kufam', 'Alexandria', 'Cairo', 'Hacen Beirut'],
            'latin': ['Gilda Display', 'Montserrat', 'Poppins'],
        }
        caption_theme = 'soft_glow'
        color_grade_preset = 'moody_lounge'
        surface_mode = 'lounge_glass_arch'
        border_radius = 20
        glass_blur = 20
        grain_opacity = 0.18
        halation_opacity = 0.20
        vignette = 0.26
    elif mood == 'bright_editorial':
        font_chains = {
            'display': ['Alexandria', 'Cairo', 'Noto Kufi Arabic', 'Hacen Beirut'],
            'caption': ['Noto Sans Arabic', 'Cairo', 'Alexandria', 'Hacen Beirut'],
            'emphasis': ['Alexandria', 'Noto Kufi Arabic', 'Cairo', 'Hacen Beirut'],
            'latin': ['Gilda Display', 'Montserrat', 'Poppins'],
        }
        caption_theme = 'chest_whisper'
        color_grade_preset = 'clean_commercial' if color_temp == 'cool' else 'warm_editorial'
        surface_mode = 'hairline_geometric'
        border_radius = 10
        glass_blur = 12
        grain_opacity = 0.12
        halation_opacity = 0.10
        vignette = 0.14
    elif pacing == 'high_energy':
        font_chains = {
            'display': ['29LT Bukra', 'Noto Kufi Arabic', 'Alexandria', 'Cairo', 'Hacen Beirut'],
            'caption': ['Almarai', 'Alexandria', 'Noto Sans Arabic', 'Hacen Beirut'],
            'emphasis': ['29LT Bukra', 'Alexandria', 'Almarai', 'Hacen Beirut'],
            'latin': ['Poppins', 'Montserrat', 'Alexandria'],
        }
        caption_theme = 'frosted_pill'
        color_grade_preset = 'crisp_tech' if color_temp == 'cool' else 'clean_commercial'
        surface_mode = 'frosted_glass'
        border_radius = 18
        glass_blur = 18
        grain_opacity = 0.10
        halation_opacity = 0.08
        vignette = 0.16
    else:
        font_chains = {
            'display': ['Noto Kufi Arabic', 'Alexandria', 'Cairo', 'Hacen Beirut'],
            'caption': ['Alexandria', 'Noto Sans Arabic', 'Almarai', 'Hacen Beirut'],
            'emphasis': ['Noto Kufi Arabic', 'Alexandria', 'Cairo', 'Hacen Beirut'],
            'latin': ['Montserrat', 'Poppins', 'Alexandria'],
        }
        caption_theme = 'one_loud_word'
        color_grade_preset = 'warm_editorial' if color_temp == 'warm' else 'natural'
        surface_mode = 'clean_translucent'
        border_radius = 16
        glass_blur = 16
        grain_opacity = 0.15
        halation_opacity = 0.13
        vignette = 0.18

    # Motion & transition mapping from measured motion energy + cut cadence
    spring_preset = motion_metrics['spring_preset']
    if motion_profile == 'kinetic_snappy':
        enter_ms, exit_ms = 195, 110
        directional_blur = True
        default_camera = {'mode': 'punchIn', 'scale': 1.08, 'anchorX': 50.0, 'anchorY': 38.0, 'driftAmp': 0.15, 'driftHz': 0.35}
        default_transition = {'type': 'whipRight', 'duration': 0.22, 'sfx': 'whoosh_soft'}
    elif motion_profile == 'punch_in':
        enter_ms, exit_ms = 225, 125
        directional_blur = (pacing == 'high_energy')
        default_camera = {'mode': 'pushIn', 'scale': 1.05, 'anchorX': 50.0, 'anchorY': 38.0, 'driftAmp': 0.20, 'driftHz': 0.28}
        default_transition = {'type': 'lightLeak' if color_temp == 'warm' else 'rackFocus', 'duration': 0.26}
    else:
        enter_ms, exit_ms = 260, 140
        directional_blur = False
        default_camera = {'mode': 'handheld', 'scale': 1.03, 'anchorX': 50.0, 'anchorY': 38.0, 'driftAmp': 0.30, 'driftHz': 0.25}
        default_transition = {'type': 'rackFocus' if mood == 'dark_luxury' else 'dissolve', 'duration': 0.30}

    # Pacing guardrails adapted to measured cut cadence while strictly keeping Sadeq Studio bounds
    if pacing == 'high_energy':
        pacing_guardrails = {
            'min_gap_between_cards_sec': 2.4,
            'breathing_valley_interval_sec': 12.0,
            'breathing_valley_min_sec': 2.2,
            'max_zoom_punches_per_15s': 2,
            'silence_clamp_ms': [180, 215],
            'default_jcut_ms': 180,
            'default_punch_in_scale': 1.12,
        }
        signature_macros = ['depth_hook_title', 'glass_stat_card', 'camera_punch_in', 'stack_tags']
    elif pacing == 'editorial':
        pacing_guardrails = {
            'min_gap_between_cards_sec': 3.0,
            'breathing_valley_interval_sec': 12.0,
            'breathing_valley_min_sec': 2.6,
            'max_zoom_punches_per_15s': 2,
            'silence_clamp_ms': [185, 230],
            'default_jcut_ms': 200,
            'default_punch_in_scale': 1.10,
        }
        signature_macros = ['hairline_frame', 'depth_hook_title', 'glass_stat_card', 'editorial_callout']
    else:
        pacing_guardrails = {
            'min_gap_between_cards_sec': 3.6,
            'breathing_valley_interval_sec': 12.0,
            'breathing_valley_min_sec': 3.0,
            'max_zoom_punches_per_15s': 2,
            'silence_clamp_ms': [195, 240],
            'default_jcut_ms': 230,
            'default_punch_in_scale': 1.08,
        }
        signature_macros = ['depth_hook_title', 'paper_quote', 'lower_third', 'hairline_frame']

    surf_rgb = color_metrics['dominant_surface_rgb']
    tint_r = max(10, min(42, int(round(surf_rgb[0] * 0.25))))
    tint_g = max(10, min(42, int(round(surf_rgb[1] * 0.25))))
    tint_b = max(10, min(42, int(round(surf_rgb[2] * 0.25))))
    surface_tint = f'rgba({tint_r},{tint_g},{tint_b},0.58)'

    ink_hex = '#F5F3EE'
    extracted_palette = {
        'brand_primary': color_metrics['dominant_surface_hex'],
        'primary_accent': color_metrics['accent_hex'],
        'ink': ink_hex,
        'surface': surface_tint,
        'p5_hex': color_metrics['p5_hex'],
        'p95_hex': color_metrics['p95_hex'],
    }

    extracted_metrics = {
        'video': video_meta,
        'cuts_count': cut_metrics['cuts_count'],
        'cuts_per_10s': cut_metrics['cuts_per_10s'],
        'cuts_timestamps': cut_metrics['cuts_timestamps'],
        'median_shot_sec': cut_metrics['median_shot_sec'],
        'mean_shot_sec': cut_metrics['mean_shot_sec'],
        'pacing_profile': pacing,
        'p5_rgb': color_metrics['p5_rgb'],
        'p5_hex': color_metrics['p5_hex'],
        'p95_rgb': color_metrics['p95_rgb'],
        'p95_hex': color_metrics['p95_hex'],
        'dominant_surface_rgb': color_metrics['dominant_surface_rgb'],
        'dominant_surface_hex': color_metrics['dominant_surface_hex'],
        'accent_rgb': color_metrics['accent_rgb'],
        'accent_hex': color_metrics['accent_hex'],
        'accent_vivid': color_metrics['accent_vivid'],
        'mean_luma': color_metrics['mean_luma'],
        'median_luma': color_metrics['median_luma'],
        'contrast_span': color_metrics['contrast_span'],
        'mood': mood,
        'color_temp_bias': color_metrics['color_temp_bias'],
        'color_temp': color_temp,
        'motion_energy': motion_metrics['motion_energy'],
        'peak_motion_energy': motion_metrics['peak_motion_energy'],
        'motion_pairs_measured': motion_metrics['pairs_measured'],
        'motion_profile': motion_profile,
        'recommended_spring_preset': spring_preset,
    }

    summary_ar = (
        f"ستايل مستخرج من فيديو مرجعي — إيقاع {pacing} "
        f"(متوسط اللقطة {cut_metrics['median_shot_sec']:.1f} ث)، "
        f"مزاج {mood}، وحركة {motion_profile}."
    )
    summary_en = (
        f"Extracted reference style — {pacing} pacing "
        f"({cut_metrics['median_shot_sec']:.2f}s median shot, {cut_metrics['cuts_per_10s']}/10s cuts), "
        f"{mood} ({color_temp}) grade, and {motion_profile} motion."
    )

    return {
        'id': pack_id,
        'version': '1.0',
        'origin': 'extracted_reference',
        'name_ar': name_ar,
        'name_en': name_en,
        'summary_ar': summary_ar,
        'summary_en': summary_en,
        'best_for': ['custom_reference', pacing, mood],
        'signature_macros': signature_macros,
        'font_chains': font_chains,
        'typography': {
            'arabic_optical_scale': 1.10,
            'line_height': 1.42,
            'whole_word_only': True,
            'isolation': True,
            'bidi_isolation': True,
            'tabular_nums': True,
            'display_weight': 800 if mood != 'bright_editorial' else 700,
            'caption_weight': 400 if mood != 'bright_editorial' else 300,
            'emphasis_weight': 800,
            'display_size': 112 if pacing != 'high_energy' else 104,
            'caption_size': 54 if mood != 'bright_editorial' else 50,
        },
        'captions': {
            'theme': caption_theme,
            'max_words_per_chunk': 3,
            'safe_y_pct': 63.0 if pacing != 'calm_story' else 64.0,
            'safe_y_range': [56.0, 70.0],
            'safe_x_max_pct': 85.0,
            'x_pct': 46.0,
            'max_width_pct': 76.0,
            'accent_bg': 'transparent' if caption_theme == 'chest_whisper' else surface_tint,
            'isolation': True,
            'line_height': 1.42,
        },
        'surface': {
            'mode': surface_mode,
            'tint': surface_tint,
            'border_hairline': 'rgba(255,255,255,0.22)' if mood != 'bright_editorial' else 'rgba(245,243,238,0.34)',
            'border_radius': border_radius,
            'glass_blur_px': glass_blur,
            'shadow': 'soft_ambient',
            'depth_behind_subject': mood in ('dark_luxury', 'warm_neutral'),
        },
        'motion': {
            'spring_preset': spring_preset,
            'enter_ms': enter_ms,
            'exit_ms': exit_ms,
            'directional_blur': directional_blur,
            'default_camera': default_camera,
            'default_transition': default_transition,
        },
        'pacing_guardrails': pacing_guardrails,
        'color_grade': {
            'preset': color_grade_preset,
            'match_footage_white_balance': True,
            'match_black_floor': True,
        },
        'film_finish': {
            'grainOpacity': grain_opacity,
            'halationOpacity': halation_opacity,
            'vignetteStrength': vignette,
            'matchWhiteBalance': True,
            'matchBlackFloor': True,
            'lutPath': None,
            'lutStrength': 0.30,
        },
        'audio_mix': {
            'sfx_kit': 'clean_tactile' if pacing == 'high_energy' else 'organic_minimal',
            'velocity_sfx': bool(motion_profile == 'kinetic_snappy' or pacing == 'high_energy'),
            'sfx_headroom_db': -20.0 if pacing == 'high_energy' else -21.0,
            'sfx_range_db': [-24.0, -18.0],
            'sfx_pitch_jitter': 0.04,
            'music_volume_db': -15.0,
            'music_duck_db': -16.0,
            'target_lufs': -14.0,
        },
        'respect_brand_memory': bool(respect_brand_memory),
        'extracted_palette': extracted_palette,
        'extracted_metrics': extracted_metrics,
        'contact_sheet_path': str(contact_sheet_path),
        'source_info': {
            'filename': video_path.name,
            'duration': video_meta['duration'],
            'width': video_meta['width'],
            'height': video_meta['height'],
            'fps': video_meta['fps'],
        },
    }


def extract_style_from_video(
    video_path: str | Path,
    name: str,
    data_dir: str | Path,
    pack_id: str | None = None,
    max_sample_frames: int = 10,
    respect_brand_memory: bool = True,
) -> dict[str, Any]:
    """Analyze a local reference video (read-only) and save an original custom Style Pack.

    Writes temp/contact-sheet outputs ONLY under `<data_dir>/.render-cache/style-extract/<slug>/`
    and persists the Style Pack JSON under `<data_dir>/style-packs/<pack_id>.json`.
    """
    src = Path(video_path).expanduser()
    if not src.is_file():
        raise FileNotFoundError(f'Reference video not found: {src}')
    if not isinstance(name, str) or not name.strip():
        raise ValueError('name must be a non-empty string')
    if not data_dir:
        raise ValueError('data_dir is required')

    clean_name = name.strip()
    if isinstance(pack_id, str) and pack_id.strip() in style_packs.BUILTIN_STYLE_PACK_IDS:
        raise ValueError(f'Cannot overwrite built-in style pack {pack_id.strip()!r}')
    resolved_id = style_packs.sanitize_custom_pack_id(pack_id, fallback_name=clean_name)

    data_root = Path(data_dir).expanduser()
    extract_dir = data_root / '.render-cache' / 'style-extract' / resolved_id
    extract_dir.mkdir(parents=True, exist_ok=True)

    video_meta = _probe_video(src)
    cut_metrics = _detect_scene_cuts(src, video_meta['duration'], threshold=12.0)

    sample_w, sample_h = _compute_sample_dimensions(video_meta['width'], video_meta['height'], max_side=360)
    timestamps = _choose_sample_timestamps(
        video_meta['duration'],
        cut_metrics['cuts_timestamps'],
        max_sample_frames=max_sample_frames,
    )

    anchor_frames: list[tuple[float, Image.Image]] = []
    motion_pairs: list[tuple[Image.Image, Image.Image]] = []
    cuts = cut_metrics['cuts_timestamps']
    pair_span_sec = 4.0 / max(video_meta['fps'], 15.0)

    for ts in timestamps:
        burst = _extract_burst_rgb_frames(src, ts, sample_w, sample_h, frame_count=4)
        if not burst:
            continue
        anchor_frames.append((ts, burst[0]))
        # Measure motion strictly within a single shot so hard cuts never fake camera motion
        crosses_cut = any((ts - 0.05) <= cut_t <= (ts + pair_span_sec + 0.08) for cut_t in cuts)
        if len(burst) >= 2 and not crosses_cut:
            motion_pairs.append((burst[0], burst[-1]))

    if not anchor_frames:
        # Fallback: extract frame at t=0
        burst0 = _extract_burst_rgb_frames(src, 0.0, sample_w, sample_h, frame_count=2)
        if not burst0:
            raise RuntimeError(f'Could not decode video frames from {src.name}')
        anchor_frames.append((0.0, burst0[0]))
        if len(burst0) >= 2:
            motion_pairs.append((burst0[0], burst0[-1]))

    color_metrics = _analyze_color_contrast_mood([img for _, img in anchor_frames])
    motion_metrics = _measure_motion_energy(motion_pairs)

    contact_sheet_path = extract_dir / 'contact_sheet.png'
    _build_contact_sheet(
        anchor_frames,
        contact_sheet_path,
        title=clean_name,
        pack_id=resolved_id,
        video_meta=video_meta,
        cut_metrics=cut_metrics,
        color_metrics=color_metrics,
        motion_metrics=motion_metrics,
    )

    draft_pack = _synthesize_style_pack(
        pack_id=resolved_id,
        name=clean_name,
        video_path=src,
        video_meta=video_meta,
        cut_metrics=cut_metrics,
        color_metrics=color_metrics,
        motion_metrics=motion_metrics,
        contact_sheet_path=contact_sheet_path,
        respect_brand_memory=respect_brand_memory,
    )
    draft_pack['extracted_metrics']['sample_count'] = len(anchor_frames)

    saved = style_packs.save_custom_style_pack(data_root, draft_pack)
    resolved_pack = style_packs.get_style_pack(saved['id'], data_dir=data_root)
    resolved_pack['pack_path'] = str(style_packs.custom_style_packs_dir(data_root) / f"{saved['id']}.json")
    return resolved_pack


def _validate_public_url(url: str) -> str:
    if not isinstance(url, str) or not url.strip():
        raise ValueError('Reference URL must be a non-empty http(s) URL')
    cleaned = url.strip()
    if any(ch.isspace() for ch in cleaned) or cleaned.startswith('-'):
        raise ValueError('Invalid reference URL format')
    parsed = urllib.parse.urlparse(cleaned)
    if parsed.scheme not in ('http', 'https') or not parsed.netloc:
        raise ValueError(f'Only public http:// or https:// URLs are supported (got {parsed.scheme!r})')
    if parsed.username or parsed.password:
        raise ValueError('Authenticated URLs with embedded credentials are not supported')
    return cleaned


def download_public_reference(
    url: str,
    data_dir: str | Path,
    *,
    timeout_sec: int = 180,
    extra_args: list[str] | None = None,
) -> dict[str, Any]:
    """Download a public reference video via `yt-dlp` into `<data_dir>/.render-cache/style-extract/downloads/`.

    Strictly refuses auth/cookie/bypass flags and gated/login-protected URLs.
    """
    clean_url = _validate_public_url(url)
    if not data_dir:
        raise ValueError('data_dir is required')

    if extra_args:
        for arg in extra_args:
            low = str(arg).strip().lower()
            for forbidden in _FORBIDDEN_DOWNLOAD_FLAGS:
                if low == forbidden or low.startswith(forbidden + '='):
                    raise ValueError(f'Refused disallowed authentication/cookie flag {arg!r}')

    yt_dlp = shutil.which('yt-dlp')
    if not yt_dlp:
        raise RuntimeError(
            'yt-dlp is not installed on PATH. Install yt-dlp locally or pass an existing local MP4 path to extract_style_from_video().'
        )

    dl_dir = Path(data_dir).expanduser() / '.render-cache' / 'style-extract' / 'downloads'
    dl_dir.mkdir(parents=True, exist_ok=True)
    url_hash = hashlib.sha256(clean_url.encode('utf-8')).hexdigest()[:10]
    out_template = str(dl_dir / f'ref_{url_hash}_%(id).32s.%(ext)s')

    cmd = [
        yt_dlp,
        '--no-cookies',
        '--no-cookies-from-browser',
        '--no-playlist',
        '--no-warnings',
        '--restrict-filenames',
        '--max-filesize', '250M',
        '-f', 'mp4/bestvideo[ext=mp4]+bestaudio[ext=m4a]/best',
        '--merge-output-format', 'mp4',
        '--no-simulate',
        '--print', 'after_move:filepath',
        '-o', out_template,
        '--',
        clean_url,
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_sec)
    if proc.returncode != 0:
        err_text = (proc.stderr or proc.stdout or '').strip()
        err_low = err_text.casefold()
        if any(tok in err_low for tok in _GATED_ERROR_TOKENS):
            raise RuntimeError(
                'Reference URL is gated, private, or requires login/CAPTCHA verification; '
                'only public reference videos without authentication are supported.'
            )
        raise RuntimeError(f'Failed to download public reference video: {err_text[:300]}')

    lines = [ln.strip() for ln in (proc.stdout or '').splitlines() if ln.strip()]
    downloaded_path = Path(lines[-1]) if lines else None
    if not downloaded_path or not downloaded_path.is_file():
        matches = sorted(dl_dir.glob(f'ref_{url_hash}_*'), key=lambda p: p.stat().st_mtime, reverse=True)
        downloaded_path = matches[0] if matches else None
    if not downloaded_path or not downloaded_path.is_file():
        raise RuntimeError('yt-dlp completed without producing a readable local video file')

    return {
        'path': str(downloaded_path),
        'url': clean_url,
        'downloads_dir': str(dl_dir),
        'size_bytes': downloaded_path.stat().st_size,
    }


def _main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description='Extract an original Sadeq Studio Style Pack from a local reference video.')
    parser.add_argument('video_path', help='Path to a local reference video file (read-only)')
    parser.add_argument('--name', required=True, help='Human-readable name for the custom Style Pack')
    parser.add_argument('--data-dir', required=True, help='Sadeq Studio local data directory (SADEQ_DATA_DIR)')
    parser.add_argument('--pack-id', default=None, help='Optional custom pack slug')
    parser.add_argument('--max-frames', type=int, default=10, help='Number of sampled frames (4..12)')
    parser.add_argument('--override-brand-memory', action='store_true', help='Use extracted palette even when project has saved brand colors')
    args = parser.parse_args(argv)

    result = extract_style_from_video(
        video_path=args.video_path,
        name=args.name,
        data_dir=args.data_dir,
        pack_id=args.pack_id,
        max_sample_frames=args.max_frames,
        respect_brand_memory=not args.override_brand_memory,
    )
    print(json.dumps({
        'id': result['id'],
        'pack_path': result.get('pack_path'),
        'contact_sheet_path': result.get('contact_sheet_path'),
        'extracted_metrics': result.get('extracted_metrics'),
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(_main())
