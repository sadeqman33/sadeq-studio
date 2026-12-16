"""Fast Apple Silicon Split-Plane Hybrid Compositor & <2s Visual Preflight Sheet
for Sadeq Studio.

Architecture:
  - Plane 1 (Video & FX): FFmpeg 8.1 `-hwaccel videotoolbox`, rotation-safe
    scaling, HDR->SDR (`tonemap` + `colorspace`), Apple Metal `coreimage`
    (`CIAffineTransform`) punch-ins & 2x-oversampled sub-pixel push-in/handheld
    drift (never jittery `zoompan`), clip transitions (`xfade`, warm light-leak
    `screen` bridge, rack-focus blur, whip-pan), V2 B-roll/PiP, optional
    3-plane behind-subject Vision depth pass, animated frosted glass (1/4-res
    blurred video plane + animated cropped 1-channel `gray` mask pipe via
    `alphamerge`), post-composite 35mm film grain (`grainmerge`) + warm
    halation + subtle vignette, hardware `h264_videotoolbox` / `hevc_videotoolbox`.
  - Plane 2 (Audio Bus): J/L-cut audio trimming with 15ms click-free fades,
    independent Voiceover + Music Bed (`sidechaincompress` ducking) + timed SFX
    (`adelay`, -18..-24 dBFS, +/-4% pitch variance) + EBU R128 -14 LUFS `loudnorm`.
  - Plane 3 (Overlay Pipe): Single warm Chromium Arabic RTL Sprite Baker
    (`sprite_baker.cjs`) + analytical damped springs & directional motion blur
    (`motion_math.py`) composited over cropped dirty bounding boxes with
    steady-state frame caching.

Source media is strictly read-only. All derived caches persist ONLY under
`<data_dir>/.render-cache/`.
"""
from __future__ import annotations

import concurrent.futures
import hashlib
import json
import math
import os
import queue
import shutil
import subprocess
import tempfile
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from PIL import Image, ImageDraw, ImageFilter, ImageFont

import motion_math as mm
import procedural_assets as pa

try:
    import numpy as np  # type: ignore
except ImportError:
    np = None  # type: ignore

try:
    import typography as _typography  # type: ignore
except Exception:
    _typography = None  # type: ignore

try:
    import vision_cutout as _vision_cutout  # type: ignore
except Exception:
    _vision_cutout = None  # type: ignore

try:
    import style_packs as _style_packs  # type: ignore
except Exception:
    _style_packs = None  # type: ignore


ROOT = Path(__file__).resolve().parent
SPRITE_BAKER = ROOT / "sprite_baker.cjs"
BUNDLED_NODE = (
    Path.home()
    / ".cache/codex-runtimes/codex-primary-runtime/dependencies/node/bin/node"
)

CARD_LAYER_TYPES = {
    "calloutFrame",
    "glassStat",
    "rtlChecklist",
    "lowerThird",
    "stackTag",
    "progressBar",
    "depthTitle",
    "glassArch",
    "paperQuote",
    "hairlineFrame",
    "deviceMockup",
    "chatMessage",
    "dataChart",
}


def _even(n: float, minimum: int = 2) -> int:
    return max(minimum, int(round(n)) // 2 * 2)


def _node_bin() -> str:
    env_node = os.environ.get("SADEQ_NODE")
    if env_node and Path(env_node).is_file():
        return env_node
    if BUNDLED_NODE.is_file():
        return str(BUNDLED_NODE)
    return shutil.which("node") or "node"


def _resolve_cache_root(data_dir: Optional[os.PathLike | str]) -> Tuple[Path, Optional[tempfile.TemporaryDirectory]]:
    """Return `(cache_data_dir, optional_temp_handle)` — never writes inside repo root."""
    if data_dir:
        p = Path(data_dir).expanduser().resolve()
        p.mkdir(parents=True, exist_ok=True)
        return p, None
    env_dir = os.environ.get("SADEQ_DATA_DIR")
    if env_dir:
        p = Path(env_dir).expanduser().resolve()
        p.mkdir(parents=True, exist_ok=True)
        return p, None
    td = tempfile.TemporaryDirectory(prefix="sadeq-hybrid-")
    return Path(td.name), td


def _parse_rate(raw: Optional[str], default: float = 30.0) -> float:
    if not raw or raw in ("0/0", "N/A"):
        return default
    if "/" in raw:
        a, b = raw.split("/", 1)
        try:
            fa, fb = float(a), float(b)
            return fa / fb if fb > 0 else default
        except ValueError:
            return default
    try:
        v = float(raw)
        return v if v > 0 else default
    except ValueError:
        return default


def probe_media(src_path: os.PathLike | str) -> Dict[str, Any]:
    """Inspect media streams via ffprobe with full display-rotation & HDR detection."""
    path = Path(src_path)
    if not path.is_file():
        raise FileNotFoundError(f"Source media not found: {path}")

    res = subprocess.run(
        [
            "ffprobe",
            "-v", "error",
            "-show_format",
            "-show_streams",
            "-of", "json",
            str(path),
        ],
        capture_output=True,
        text=True,
        timeout=30,
    )
    if res.returncode != 0:
        raise RuntimeError(f"ffprobe failed on {path}: {res.stderr[-800:]}")
    data = json.loads(res.stdout or "{}")
    streams = data.get("streams", [])
    fmt = data.get("format", {})

    v = next((s for s in streams if s.get("codec_type") == "video"), None)
    a = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if v is None:
        raise ValueError(f"No video stream found in {path}")

    coded_w = int(v.get("width", 0))
    coded_h = int(v.get("height", 0))

    rotation = 0
    tags = v.get("tags") or {}
    if "rotate" in tags:
        try:
            rotation = int(round(float(tags["rotate"])))
        except (ValueError, TypeError):
            rotation = 0
    for sd in v.get("side_data_list") or []:
        if "rotation" in sd:
            try:
                rotation = int(round(float(sd["rotation"])))
            except (ValueError, TypeError):
                pass

    if abs(rotation) % 180 == 90:
        disp_w, disp_h = coded_h, coded_w
    else:
        disp_w, disp_h = coded_w, coded_h

    color_trc = str(v.get("color_transfer") or "").lower()
    color_pri = str(v.get("color_primaries") or "").lower()
    hdr = color_trc in ("arib-std-b67", "smpte2084") or color_pri == "bt2020"

    duration = float(fmt.get("duration") or v.get("duration") or 0.0)
    fps = _parse_rate(v.get("avg_frame_rate") or v.get("r_frame_rate"), 30.0)

    return {
        "path": str(path),
        "width": disp_w,
        "height": disp_h,
        "coded_width": coded_w,
        "coded_height": coded_h,
        "rotation": rotation,
        "duration": duration,
        "fps": fps,
        "hdr": hdr,
        "color_transfer": color_trc,
        "has_audio": a is not None,
        "codec": str(v.get("codec_name") or ""),
    }


def ensure_proxy(
    src_path: os.PathLike | str,
    data_dir: os.PathLike | str,
    max_dim: int = 1080,
) -> Path:
    """Create & cache a short-GOP (`-g 15`) VideoToolbox H.264 scrubbing proxy.

    Uses Apple Silicon `scale_vt` + `h264_videotoolbox` when safe (non-HDR,
    unrotated H.264/HEVC), falling back cleanly to software scale/tonemap +
    VideoToolbox or libx264 when needed. Persists strictly under
    `<data_dir>/.render-cache/proxies/`. Source media is never modified.
    """
    src = Path(src_path).expanduser().resolve()
    meta = probe_media(src)
    st = src.stat()
    max_dim = max(128, int(max_dim))

    dw, dh = meta["width"], meta["height"]
    scale_ratio = min(1.0, max_dim / max(1, max(dw, dh)))
    tw = _even(dw * scale_ratio)
    th = _even(dh * scale_ratio)

    key = hashlib.sha256(
        json.dumps(
            {
                "v": 1,
                "src": str(src),
                "size": st.st_size,
                "mtime_ns": st.st_mtime_ns,
                "tw": tw,
                "th": th,
            },
            sort_keys=True,
        ).encode()
    ).hexdigest()[:16]

    proxy_dir = Path(data_dir).expanduser().resolve() / ".render-cache" / "proxies"
    proxy_dir.mkdir(parents=True, exist_ok=True)
    target = proxy_dir / f"proxy_{tw}x{th}_{key}.mp4"
    if target.is_file() and target.stat().st_size > 0:
        return target

    tmp = proxy_dir / f".tmp_{uuid.uuid4().hex}_{target.name}"
    bitrate = "6M" if max(tw, th) >= 1080 else "3.5M"
    audio_args = ["-map", "0:a:0?", "-c:a", "aac", "-ar", "48000", "-ac", "2"] if meta["has_audio"] else ["-an"]

    try:
        # Fast GPU path: VideoToolbox decode + scale_vt + h264_videotoolbox short GOP
        vt_ok = False
        if not meta["hdr"] and abs(meta["rotation"]) % 360 == 0 and meta["codec"] in ("h264", "hevc", "prores"):
            cmd_vt = [
                "ffmpeg", "-nostdin", "-v", "error",
                "-hwaccel", "videotoolbox",
                "-hwaccel_output_format", "videotoolbox_vld",
                "-i", str(src),
                "-vf", f"scale_vt={tw}:{th}",
                "-map", "0:v:0",
                *audio_args,
                "-c:v", "h264_videotoolbox",
                "-profile:v", "high",
                "-g", "15",
                "-b:v", bitrate,
                "-color_primaries", "bt709",
                "-color_trc", "bt709",
                "-colorspace", "bt709",
                "-movflags", "+faststart",
                "-y", str(tmp),
            ]
            res = subprocess.run(cmd_vt, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=180)
            vt_ok = res.returncode == 0 and tmp.is_file() and tmp.stat().st_size > 0

        if not vt_ok:
            tmp.unlink(missing_ok=True)
            vf_parts = []
            if meta["hdr"]:
                vf_parts.append(
                    "format=gbrpf32le,tonemap=hable:desat=0,colorspace=all=bt709:iall=bt2020:fast=1"
                )
            vf_parts.append(f"scale={tw}:{th}:flags=bicubic,setsar=1,format=yuv420p")
            vf = ",".join(vf_parts)
            cmd_fb = [
                "ffmpeg", "-nostdin", "-v", "error",
                "-i", str(src),
                "-vf", vf,
                "-map", "0:v:0",
                *audio_args,
                "-c:v", "h264_videotoolbox",
                "-profile:v", "high",
                "-g", "15",
                "-b:v", bitrate,
                "-pix_fmt", "yuv420p",
                "-color_primaries", "bt709",
                "-color_trc", "bt709",
                "-colorspace", "bt709",
                "-movflags", "+faststart",
                "-y", str(tmp),
            ]
            res2 = subprocess.run(cmd_fb, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=180)
            if res2.returncode != 0 or not tmp.is_file() or tmp.stat().st_size == 0:
                tmp.unlink(missing_ok=True)
                cmd_sw = [
                    "ffmpeg", "-nostdin", "-v", "error",
                    "-i", str(src),
                    "-vf", vf,
                    "-map", "0:v:0",
                    *audio_args,
                    "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-g", "15",
                    "-pix_fmt", "yuv420p", "-movflags", "+faststart",
                    "-y", str(tmp),
                ]
                res3 = subprocess.run(cmd_sw, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=180)
                if res3.returncode != 0 or not tmp.is_file() or tmp.stat().st_size == 0:
                    raise RuntimeError(f"Proxy generation failed: {res3.stderr.decode('utf-8', 'replace')[-800:]}")

        tmp.replace(target)
        return target
    finally:
        tmp.unlink(missing_ok=True)


def _rgb_to_hex(rgb: Tuple[int, int, int]) -> str:
    return f"#{rgb[0]:02x}{rgb[1]:02x}{rgb[2]:02x}"


def _percentile_u8(values: bytes, pct: float) -> int:
    if not values:
        return 0
    hist = [0] * 256
    for v in values:
        hist[v] += 1
    target = int(round((len(values) - 1) * pct))
    acc = 0
    for idx, count in enumerate(hist):
        acc += count
        if acc > target:
            return idx
    return 255


def sample_footage_light(src_path: os.PathLike | str, t: float = 0.5) -> Dict[str, Any]:
    """Sample p5 black floor and p95 white point RGB from real footage at time `t`.

    Computes optically harmonized graphic white (`graphic_white_hex`) and lifted
    black floor (`graphic_black_hex`) so overlays sit naturally inside camera
    footage instead of clashing with pure digital `#FFFFFF` / `#000000`.
    """
    meta = probe_media(src_path)
    dur = max(0.0, float(meta.get("duration", 0.0)))
    seek_t = max(0.0, min(float(t), max(0.0, dur - 0.05))) if dur > 0 else 0.0

    # Downsample to <=128px max dimension for <60ms sampling speed
    dw, dh = max(2, meta["width"]), max(2, meta["height"])
    ratio = min(1.0, 128.0 / max(dw, dh))
    sw = _even(max(16, dw * ratio))
    sh = _even(max(16, dh * ratio))

    vf_parts = []
    if meta["hdr"]:
        vf_parts.append("format=gbrpf32le,tonemap=hable:desat=0,colorspace=all=bt709:iall=bt2020:fast=1")
    vf_parts.append(f"scale={sw}:{sh}:flags=area")
    vf = ",".join(vf_parts)

    cmd = [
        "ffmpeg", "-nostdin", "-v", "error",
        "-ss", f"{seek_t:.3f}",
        "-i", str(src_path),
        "-frames:v", "1",
        "-vf", vf,
        "-f", "rawvideo",
        "-pix_fmt", "rgb24",
        "pipe:1",
    ]
    res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=20)
    raw = res.stdout
    expected = sw * sh * 3
    if res.returncode != 0 or len(raw) < expected:
        # Safe neutral editorial fallback if seek fails on exotic media
        return {
            "t": seek_t,
            "p5_black_rgb": (18, 17, 16),
            "p95_white_rgb": (244, 240, 234),
            "black_floor_hex": "#121110",
            "white_point_hex": "#f4f0ea",
            "graphic_white_hex": "#f5f2ec",
            "graphic_black_hex": "#161514",
            "warmth_shift": 0.04,
        }

    frame = raw[:expected]
    if np is not None:
        arr = np.frombuffer(frame, dtype=np.uint8).reshape((-1, 3))
        p5 = tuple(int(round(x)) for x in np.percentile(arr, 5, axis=0))
        p95 = tuple(int(round(x)) for x in np.percentile(arr, 95, axis=0))
    else:
        r_ch = frame[0::3]
        g_ch = frame[1::3]
        b_ch = frame[2::3]
        p5 = (_percentile_u8(r_ch, 0.05), _percentile_u8(g_ch, 0.05), _percentile_u8(b_ch, 0.05))
        p95 = (_percentile_u8(r_ch, 0.95), _percentile_u8(g_ch, 0.95), _percentile_u8(b_ch, 0.95))

    # Harmonize graphic white subtly toward scene white temperature while preserving legibility
    p95_max = max(1, max(p95))
    tint_r = 248.0 * (0.78 + 0.22 * (p95[0] / p95_max))
    tint_g = 247.0 * (0.78 + 0.22 * (p95[1] / p95_max))
    tint_b = 245.0 * (0.78 + 0.22 * (p95[2] / p95_max))
    g_white = (
        max(224, min(252, int(round(tint_r)))),
        max(224, min(252, int(round(tint_g)))),
        max(220, min(252, int(round(tint_b)))),
    )

    # Lift graphic black slightly toward camera black floor (bounded dark so contrast stays high)
    g_black = (
        max(12, min(42, int(round(0.65 * 18 + 0.35 * p5[0])))),
        max(12, min(42, int(round(0.65 * 17 + 0.35 * p5[1])))),
        max(12, min(42, int(round(0.65 * 16 + 0.35 * p5[2])))),
    )
    warmth = round((p95[0] - p95[2]) / 255.0, 4)

    return {
        "t": round(seek_t, 3),
        "p5_black_rgb": p5,
        "p95_white_rgb": p95,
        "black_floor_hex": _rgb_to_hex(p5),
        "white_point_hex": _rgb_to_hex(p95),
        "graphic_white_hex": _rgb_to_hex(g_white),
        "graphic_black_hex": _rgb_to_hex(g_black),
        "warmth_shift": warmth,
    }


# ---------------------------------------------------------------------------
# Work Spec Parsing & Normalization (Timeline v2 + Legacy v1)
# ---------------------------------------------------------------------------
def _resolve_asset_path(item: Dict[str, Any], assets_by_id: Dict[str, Dict[str, Any]]) -> str:
    if item.get("path"):
        return str(item["path"])
    if item.get("srcPath"):
        return str(item["srcPath"])
    aid = item.get("asset")
    if aid and aid in assets_by_id:
        return str(assets_by_id[aid]["path"])
    raise ValueError(f"Cannot resolve media path for clip/layer: {item.get('id') or item}")


def _normalize_work_spec(
    work_spec: Dict[str, Any],
    width: int,
    height: int,
    fps: int,
) -> Dict[str, Any]:
    """Normalize Timeline v2 or legacy v1 dict into a canonical render plan."""
    assets_list = work_spec.get("assets") or []
    assets_by_id = {a["id"]: a for a in assets_list if isinstance(a, dict) and "id" in a}
    overlay_assets = {
        a["id"]: a for a in (work_spec.get("overlay_assets") or [])
        if isinstance(a, dict) and "id" in a
    }

    raw_clips = work_spec.get("timeline")
    if raw_clips is None:
        raw_clips = work_spec.get("clips") or []
    if not raw_clips:
        raise ValueError("work_spec must contain at least one clip in `timeline` or `clips`")

    # Probe unique media paths once
    meta_cache: Dict[str, Dict[str, Any]] = {}
    def get_meta(p: str) -> Dict[str, Any]:
        resolved = str(Path(p).expanduser().resolve())
        if resolved not in meta_cache:
            meta_cache[resolved] = probe_media(resolved)
        return meta_cache[resolved]

    clips: List[Dict[str, Any]] = []
    extra_sfx: List[Dict[str, Any]] = []
    legacy_clip_overlays: List[Dict[str, Any]] = []

    cursor_t = 0.0
    for idx, rc in enumerate(raw_clips):
        cpath = _resolve_asset_path(rc, assets_by_id)
        meta = get_meta(cpath)
        start = max(0.0, float(rc.get("start", 0.0)))
        end_raw = rc.get("end")
        end = float(end_raw) if end_raw is not None else meta["duration"]
        if end <= start:
            raise ValueError(f"Clip {idx} has invalid range [{start}, {end}]")

        speed = max(0.25, min(4.0, float(rc.get("speed", 1.0))))
        src_dur = end - start
        out_dur = src_dur / speed

        trans = rc.get("transitionOut") or rc.get("transition_out") or "cut"
        if isinstance(trans, str):
            trans_dict: Dict[str, Any] = {"preset": trans, "duration": 0.0 if trans == "cut" else 0.35}
        elif isinstance(trans, dict):
            trans_dict = dict(trans)
            trans_dict.setdefault("preset", "cut")
            trans_dict.setdefault("duration", 0.0 if trans_dict["preset"] == "cut" else 0.35)
        else:
            trans_dict = {"preset": "cut", "duration": 0.0}

        if idx == len(raw_clips) - 1:
            trans_dict = {"preset": "cut", "duration": 0.0}

        trans_preset = str(trans_dict.get("preset", "cut"))
        trans_dur = 0.0 if trans_preset == "cut" else max(0.08, min(float(trans_dict.get("duration", 0.35)), out_dur * 0.45))

        cam = rc.get("camera") or {}
        if isinstance(cam, str):
            cam = {"mode": cam}
        elif not isinstance(cam, dict):
            cam = {}

        clip_entry = {
            "index": idx,
            "id": str(rc.get("id") or f"clip_{idx}"),
            "path": str(Path(cpath).expanduser().resolve()),
            "meta": meta,
            "start": start,
            "end": end,
            "src_duration": src_dur,
            "out_duration": out_dur,
            "speed": speed,
            "timeline_start": cursor_t,
            "timeline_end": cursor_t + out_dur,
            "mute": bool(rc.get("mute", False)),
            "audioGain": float(rc.get("audioGain", 0.0)),
            "audioLeadMs": float(rc.get("audioLeadMs", 0.0)),
            "audioLagMs": float(rc.get("audioLagMs", 0.0)),
            "camera": cam,
            "color": dict(rc.get("color") or {}),
            "fit": str(rc.get("fit") or "cover"),
            "transitionOut": {
                "preset": trans_preset,
                "duration": trans_dur,
                "sfx": trans_dict.get("sfx"),
            },
        }
        clips.append(clip_entry)

        # Legacy v1 clip-level text overlay compatibility
        if rc.get("text"):
            ts = float(rc.get("textStart", 0.0))
            te = float(rc.get("textEnd", out_dur))
            if te > ts:
                legacy_clip_overlays.append(
                    {
                        "id": f"clip_text_{idx}",
                        "type": "text",
                        "text": str(rc["text"]),
                        "start": cursor_t + ts,
                        "end": cursor_t + min(te, out_dur),
                        "x": 50.0,
                        "y": float(rc.get("textY", 63.0)),
                        "width": 78.0,
                        "fontSize": 66.0,
                        "font": (work_spec.get("typography") or {}).get("font", "Alexandria"),
                        "color": "#ffffff",
                        "spring": "editorial_settle",
                    }
                )

        # Schedule transition SFX if specified
        if trans_dict.get("sfx") and idx < len(raw_clips) - 1:
            cut_time = cursor_t + out_dur - (trans_dur * 0.5)
            extra_sfx.append(
                {
                    "id": f"trans_sfx_{idx}",
                    "preset": str(trans_dict["sfx"]),
                    "at": max(0.0, cut_time - 0.08),
                    "volumeDb": -20.0,
                }
            )

        # Advance timeline cursor (overlapping clips when xfade transition is active)
        if trans_preset != "cut" and trans_dur > 0.0 and idx < len(raw_clips) - 1:
            cursor_t += out_dur - trans_dur
        else:
            cursor_t += out_dur

    total_duration = max(1.0 / fps, cursor_t)

    # Normalize V2 B-roll / PiP clips
    v2_clips: List[Dict[str, Any]] = []
    for idx, vc in enumerate(work_spec.get("v2_clips") or []):
        vpath = _resolve_asset_path(vc, assets_by_id)
        vmeta = get_meta(vpath)
        v_start = max(0.0, float(vc.get("start", 0.0)))
        v_dur = float(vc.get("duration") or max(0.2, float(vc.get("end", vmeta["duration"])) - v_start))
        v_at = max(0.0, float(vc.get("at", 0.0)))
        v2_clips.append(
            {
                "id": str(vc.get("id") or f"v2_{idx}"),
                "path": str(Path(vpath).expanduser().resolve()),
                "meta": vmeta,
                "start": v_start,
                "duration": min(v_dur, max(0.05, total_duration - v_at)),
                "at": v_at,
                "mode": str(vc.get("mode") or "cutaway"),
                "pipRect": dict(vc.get("pipRect") or {"x": 62, "y": 14, "w": 32, "h": 28}),
                "mute": bool(vc.get("mute", True)),
            }
        )

    # Normalize overlays: caption_track + layers + legacy clip text
    overlays: List[Dict[str, Any]] = []
    cap_track = work_spec.get("caption_track")
    if isinstance(cap_track, dict) and cap_track.get("enabled", True):
        phrases = cap_track.get("phrases") or []
        for pi, ph in enumerate(phrases):
            ps = float(ph.get("start", 0.0))
            pe = float(ph.get("end", 0.0))
            if pe <= ps:
                continue
            words = ph.get("words") or []
            entry = {
                "id": str(ph.get("id") or f"cap_{pi}"),
                "type": "caption_phrase",
                "start": ps,
                "end": pe,
                "text": str(ph.get("text") or " ".join(w.get("text", "") for w in words)),
                "words": words,
                "theme": ph.get("theme") or cap_track.get("theme", "clean_word_highlight"),
                "font": ph.get("font") or cap_track.get("font", "Alexandria"),
                "emphasisFont": ph.get("emphasisFont") or cap_track.get("emphasisFont") or cap_track.get("font", "Alexandria"),
                "fontWeight": ph.get("fontWeight") or cap_track.get("fontWeight"),
                "emphasisWeight": ph.get("emphasisWeight") or cap_track.get("emphasisWeight", 900),
                "fontSize": ph.get("fontSize") or cap_track.get("fontSize", 56),
                "x": float(ph.get("x", cap_track.get("x", 50.0))),
                "y": float(ph.get("y", cap_track.get("y", 63.0))),
                "maxWidthPct": float(ph.get("maxWidthPct", cap_track.get("maxWidthPct", 78.0))),
                "color": ph.get("color") or cap_track.get("color"),
                "emphasisColor": ph.get("emphasisColor") or cap_track.get("emphasisColor"),
                "accentBg": ph.get("accentBg") or cap_track.get("accentBg"),
                "glass": bool(ph.get("glass", cap_track.get("theme") == "frosted_pill")),
                "stroke": ph.get("stroke", cap_track.get("stroke")),
                "shadow": ph.get("shadow", cap_track.get("shadow")),
                "enterDuration": float(ph.get("enterDuration", 0.16)),
                "exitDuration": float(ph.get("exitDuration", 0.10)),
                "spring": ph.get("spring") or cap_track.get("spring") or "editorial_settle",
                "directionalBlur": False,
                "opacity": float(ph.get("opacity", 1.0)),
                "rotation": 0.0,
                "zPlane": "front",
            }
            overlays.append(entry)

    overlays.extend(legacy_clip_overlays)

    for li, layer in enumerate(work_spec.get("layers") or []):
        if not isinstance(layer, dict) or not layer.get("enabled", True):
            continue
        ls = float(layer.get("start", 0.0))
        le = float(layer.get("end", 0.0))
        if le <= ls:
            continue
        lcopy = dict(layer)
        lcopy["id"] = str(layer.get("id") or f"layer_{li}")
        lcopy["start"] = ls
        lcopy["end"] = le
        lcopy.setdefault("x", 50.0)
        lcopy.setdefault("y", 50.0)
        lcopy.setdefault("opacity", 1.0)
        lcopy.setdefault("rotation", 0.0)
        lcopy.setdefault("zPlane", "behind_subject" if lcopy.get("type") in ("depthTitle", "glassArch") else "front")

        # Resolve image/icon/deviceMockup paths from overlay_assets or assets if needed
        if lcopy.get("type") in ("image", "icon", "deviceMockup"):
            if not lcopy.get("imagePath") and not lcopy.get("srcPath") and not lcopy.get("path"):
                oa = overlay_assets.get(lcopy.get("asset")) or assets_by_id.get(lcopy.get("asset"))
                if oa and oa.get("path"):
                    lcopy["srcPath"] = str(oa["path"])
                    if lcopy.get("type") == "deviceMockup":
                        lcopy["imagePath"] = str(oa["path"])
            elif lcopy.get("type") == "deviceMockup" and not lcopy.get("imagePath"):
                lcopy["imagePath"] = str(lcopy.get("srcPath") or lcopy.get("path"))

        if lcopy.get("sfx"):
            extra_sfx.append(
                {
                    "id": f"layer_sfx_{lcopy['id']}",
                    "preset": str(lcopy["sfx"]),
                    "at": ls,
                    "volumeDb": float(lcopy.get("sfxVolumeDb", -21.0)),
                }
            )
        overlays.append(lcopy)

    # Normalize rack-focus depth cues (supports dict, list of cues, or static focusPlane)
    rack_focus_cues = _normalize_rack_focus_cues(work_spec, total_duration)
    static_focus_plane: Optional[float] = None
    if work_spec.get("focusPlane") is not None:
        try:
            static_focus_plane = mm._resolve_depth_plane(work_spec["focusPlane"])
        except ValueError:
            static_focus_plane = None

    # Audio tracks + optional automatic velocity-driven SFX planning
    raw_audio = dict(work_spec.get("audio_tracks") or {})
    explicit_sfx_list = list(raw_audio.get("sfx") or []) + extra_sfx
    vel_sfx_cfg = _resolve_velocity_sfx_cfg(work_spec, raw_audio)
    auto_velocity_sfx: List[Dict[str, Any]] = []
    if vel_sfx_cfg["enabled"]:
        motion_events = _collect_motion_sfx_events(clips, overlays, width, height)
        explicit_times = [
            float(s["at"])
            for s in explicit_sfx_list
            if isinstance(s, dict) and s.get("at") is not None
        ]
        auto_velocity_sfx = mm.plan_velocity_sfx(
            motion_events,
            min_speed=vel_sfx_cfg["min_speed"],
            cooldown_sec=vel_sfx_cfg["cooldown_sec"],
            existing_times=explicit_times,
        )

    sfx_list = explicit_sfx_list + auto_velocity_sfx
    audio_tracks = {
        "voiceover": raw_audio.get("voiceover"),
        "music": raw_audio.get("music"),
        "sfx": sfx_list,
    }

    film_finish = dict(work_spec.get("film_finish") or {})
    return {
        "width": width,
        "height": height,
        "fps": fps,
        "total_duration": total_duration,
        "total_frames": max(1, int(round(total_duration * fps))),
        "clips": clips,
        "v2_clips": v2_clips,
        "overlays": overlays,
        "audio_tracks": audio_tracks,
        "auto_velocity_sfx": auto_velocity_sfx,
        "rack_focus_cues": rack_focus_cues,
        "focus_plane": static_focus_plane,
        "focus_max_sigma": float(work_spec.get("focusMaxSigma", 10.0)),
        "film_finish": film_finish,
        "typography": dict(work_spec.get("typography") or {}),
        "profile": dict(work_spec.get("profile") or {}),
    }


def _resolve_velocity_sfx_cfg(
    work_spec: Dict[str, Any],
    raw_audio: Dict[str, Any],
) -> Dict[str, Any]:
    """Check whether velocity-driven SFX is enabled via work_spec or Style Pack audio_mix."""
    enabled = False
    min_speed = 450.0
    cooldown_sec = 0.65

    raw_flag = work_spec.get("autoVelocitySfx")
    if raw_flag is None:
        raw_flag = raw_audio.get("autoVelocitySfx", raw_audio.get("velocitySfx"))
    if isinstance(raw_flag, dict):
        enabled = bool(raw_flag.get("enabled", True))
        if raw_flag.get("minSpeed") is not None:
            min_speed = float(raw_flag["minSpeed"])
        if raw_flag.get("cooldownSec") is not None:
            cooldown_sec = float(raw_flag["cooldownSec"])
    elif raw_flag is not None:
        enabled = bool(raw_flag)

    if not enabled:
        amix = work_spec.get("audio_mix")
        if isinstance(amix, dict) and amix.get("velocity_sfx"):
            enabled = True
            if amix.get("velocity_sfx_min_speed") is not None:
                min_speed = float(amix["velocity_sfx_min_speed"])
            if amix.get("velocity_sfx_cooldown_sec") is not None:
                cooldown_sec = float(amix["velocity_sfx_cooldown_sec"])

    if not enabled:
        sp = work_spec.get("style_pack")
        if isinstance(sp, dict):
            sp_amix = sp.get("audio_mix")
            if isinstance(sp_amix, dict) and sp_amix.get("velocity_sfx"):
                enabled = True
        elif isinstance(sp, str) and sp and _style_packs is not None and hasattr(_style_packs, "get_style_pack"):
            try:
                pack = _style_packs.get_style_pack(sp)
                sp_amix = (pack or {}).get("audio_mix")
                if isinstance(sp_amix, dict) and sp_amix.get("velocity_sfx"):
                    enabled = True
            except Exception:
                pass

    return {
        "enabled": enabled,
        "min_speed": max(1.0, min_speed),
        "cooldown_sec": max(0.0, cooldown_sec),
    }


def _collect_motion_sfx_events(
    clips: List[Dict[str, Any]],
    overlays: List[Dict[str, Any]],
    width: int,
    height: int,
) -> List[Dict[str, Any]]:
    """Extract analytical peak-velocity motion events from clip transitions and overlay animations."""
    events: List[Dict[str, Any]] = []
    scale_ref = min(width, height) / 1080.0

    # 1. Clip transitions (whipLeft/whipRight/lightLeak/rackFocus) without explicit transition SFX
    for ci in range(len(clips) - 1):
        c = clips[ci]
        tr = c["transitionOut"]
        preset = tr["preset"]
        td = float(tr["duration"])
        if preset == "cut" or td <= 0.01 or tr.get("sfx"):
            continue
        cut_t = max(0.0, c["timeline_end"] - td * 0.5)
        if preset in ("whipLeft", "whipRight"):
            peak_speed = mm.estimate_peak_velocity(width * 0.85, duration=td, curve=mm.IN_OUT_QUART)
            events.append({"id": f"clip_tr_{ci}", "at": cut_t, "speed": peak_speed, "kind": preset})
        elif preset in ("lightLeak", "rackFocus"):
            peak_speed = mm.estimate_peak_velocity(width * 0.45, duration=td, curve=mm.EXPO_OUT)
            events.append({"id": f"clip_tr_{ci}", "at": cut_t, "speed": peak_speed, "kind": preset})

    # 2. Card & kinetic overlay entrances / exits (skip quiet captions to avoid audio clutter)
    for ov in overlays:
        ltype = str(ov.get("type") or "text")
        if ltype == "caption_phrase":
            continue
        if ov.get("sfx"):
            continue

        start = float(ov["start"])
        end = float(ov["end"])
        dur = max(0.04, end - start)
        default_enter = 0.26 if ltype in CARD_LAYER_TYPES else 0.20
        enter_dur = min(float(ov.get("enterDuration", default_enter)), dur * 0.55)
        exit_dur_raw = ov.get("exitDuration")
        exit_dur = min(
            float(exit_dur_raw) if exit_dur_raw is not None else mm.asymmetric_exit_duration(enter_dur),
            dur * 0.45,
        )

        spring_name = ov.get("spring")
        if spring_name is None:
            if ltype in ("glassStat", "calloutFrame", "rtlChecklist", "lowerThird", "stackTag", "progressBar", "deviceMockup", "chatMessage", "dataChart"):
                spring_name = "snappy_card"
            elif ltype in ("depthTitle", "glassArch", "paperQuote", "hairlineFrame"):
                spring_name = "editorial_settle"
            elif ov.get("bankMotion") in ("rubberPop", "wordDrop"):
                spring_name = "kinetic_pop"

        bank = ov.get("bankMotion")
        motion = ov.get("motion", "plain")
        travel_enter = 0.0
        travel_exit = 0.0
        enter_kind = "enter"

        if bank == "riseUp":
            travel_enter = 54.0 * scale_ref
            travel_exit = travel_enter * 0.45
        elif bank == "wordDrop":
            travel_enter = 68.0 * scale_ref
            enter_kind = "pop"
        elif bank == "rubberPop":
            travel_enter = 72.0 * scale_ref
            enter_kind = "pop"
        elif ltype in ("glassStat", "calloutFrame", "rtlChecklist", "paperQuote", "progressBar", "chatMessage", "dataChart"):
            travel_enter = 46.0 * scale_ref
            travel_exit = travel_enter * 0.55
            enter_kind = "pop" if ltype in ("glassStat", "chatMessage") else "slide"
        elif ltype == "hairlineFrame":
            travel_enter = 44.0 * scale_ref
            travel_exit = travel_enter * 0.55
            enter_kind = "slide"
        elif ltype == "deviceMockup":
            travel_enter = 68.0 * scale_ref
            travel_exit = travel_enter * 0.60
            enter_kind = "slide"
        elif ltype == "lowerThird":
            travel_enter = 74.0 * scale_ref
            travel_exit = travel_enter * 0.60
            enter_kind = "slide"
        elif ltype in ("depthTitle", "glassArch"):
            travel_enter = 42.0 * scale_ref
            enter_kind = "slide"
        elif motion in ("pop", "kinetic"):
            travel_enter = 36.0 * scale_ref
            enter_kind = "pop"

        if travel_enter > 1.0:
            v_enter = mm.estimate_peak_velocity(
                travel_enter,
                duration=enter_dur,
                spring_preset=spring_name,
                curve=mm.EXPO_OUT,
            )
            events.append(
                {
                    "id": f"{ov['id']}_in",
                    "at": start,
                    "speed": v_enter,
                    "kind": enter_kind,
                }
            )
        if travel_exit > 1.0 and exit_dur > 0.02:
            v_exit = mm.estimate_peak_velocity(
                travel_exit,
                duration=exit_dur,
                spring_preset=None,
                curve=mm.EXPO_IN,
            )
            events.append(
                {
                    "id": f"{ov['id']}_out",
                    "at": max(start + enter_dur, end - exit_dur),
                    "speed": v_exit,
                    "kind": "slide",
                }
            )

    return events


def _normalize_rack_focus_cues(
    work_spec: Dict[str, Any],
    total_duration: float,
) -> List[Dict[str, Any]]:
    raw = work_spec.get("rackFocus")
    if raw is None:
        raw = work_spec.get("rack_focus")
    if not raw:
        return []
    items = [raw] if isinstance(raw, dict) else (list(raw) if isinstance(raw, list) else [])
    cues: List[Dict[str, Any]] = []
    for idx, item in enumerate(items):
        if not isinstance(item, dict):
            continue
        start = max(0.0, float(item.get("start", 0.0)))
        end = float(item.get("end", start + float(item.get("duration", 0.45))))
        if end <= start:
            end = start + 0.05
        from_raw = item.get("fromPlane", item.get("from_plane", "subject"))
        to_raw = item.get("toPlane", item.get("to_plane", "foreground"))
        try:
            from_pos = mm._resolve_depth_plane(from_raw)
            to_pos = mm._resolve_depth_plane(to_raw)
        except ValueError:
            continue
        hold_end_raw = item.get("holdEnd", item.get("hold_end"))
        hold_end = float(hold_end_raw) if hold_end_raw is not None else None
        max_sigma = max(0.0, float(item.get("maxSigma", item.get("max_sigma", 10.0))))
        cues.append(
            {
                "id": str(item.get("id") or f"rf_{idx}"),
                "start": min(start, total_duration),
                "end": min(end, total_duration + 0.05),
                "from_pos": from_pos,
                "to_pos": to_pos,
                "hold_end": hold_end,
                "max_sigma": max_sigma,
            }
        )
    cues.sort(key=lambda c: c["start"])
    return cues


def _eval_focus_state(plan: Dict[str, Any], t: float) -> Optional[Tuple[float, float, bool]]:
    """Evaluate active optical focus plane `(focus_pos, max_sigma, transitioning)` at time `t`."""
    cues = plan.get("rack_focus_cues") or []
    if cues:
        # Before first cue starts, rest on the first cue's from_pos
        if t < cues[0]["start"]:
            return cues[0]["from_pos"], cues[0]["max_sigma"], False
        active_pos = cues[0]["from_pos"]
        active_sigma = cues[0]["max_sigma"]
        for cue in cues:
            if cue["start"] <= t <= cue["end"]:
                span = max(1e-4, cue["end"] - cue["start"])
                u = mm.clamp((t - cue["start"]) / span, 0.0, 1.0)
                pos = mm.interpolate_focus_plane(cue["from_pos"], cue["to_pos"], u)
                return pos, cue["max_sigma"], True
            if t > cue["end"]:
                if cue["hold_end"] is not None and t > cue["hold_end"]:
                    active_pos = 1.0  # return smoothly to subject after bounded hold
                else:
                    active_pos = cue["to_pos"]
                active_sigma = cue["max_sigma"]
        return active_pos, active_sigma, False

    if plan.get("focus_plane") is not None:
        return float(plan["focus_plane"]), float(plan.get("focus_max_sigma", 10.0)), False
    return None


def _clip_rack_focus_blur_at(plan: Dict[str, Any], t: float) -> float:
    """Return smooth optical blur sigma at time `t` during clip-to-clip `rackFocus` transitions."""
    clips = plan.get("clips") or []
    for i in range(len(clips) - 1):
        tr = clips[i]["transitionOut"]
        if tr.get("preset") != "rackFocus":
            continue
        td = float(tr.get("duration", 0.0))
        if td <= 0.01:
            continue
        cut_mid = float(clips[i]["timeline_end"]) - td * 0.5
        half_win = td * 0.9
        dist = abs(t - cut_mid)
        if dist < half_win:
            # Smooth bell curve peaking at 11.0 at the cut midpoint
            u = 1.0 - (dist / half_win)
            return round(11.0 * (u * u * (3.0 - 2.0 * u)), 3)
    return 0.0


def _build_subject_rack_focus_filters(
    plan: Dict[str, Any],
    total_dur: float,
    scale_ref: float,
) -> List[str]:
    """Build fast timeline-enabled SIMD FFmpeg `gblur` filters for subject-plane rack focus."""
    cues = plan.get("rack_focus_cues") or []
    if not cues and plan.get("focus_plane") is None:
        return []

    filters: List[str] = []
    if not cues:
        sig = mm.depth_blur_sigma("subject", float(plan["focus_plane"]), max_sigma=float(plan.get("focus_max_sigma", 10.0))) * scale_ref
        if sig >= 0.35:
            filters.append(f"gblur=sigma={sig:.2f}:steps=2")
        return filters

    # Build contiguous non-overlapping time segments across [0, total_dur]
    segments: List[Tuple[float, float, float]] = []
    cursor = 0.0
    for idx, cue in enumerate(cues):
        c_start = max(cursor, float(cue["start"]))
        c_end = max(c_start, float(cue["end"]))
        max_sig = float(cue["max_sigma"])

        # Pre-cue hold before first cue
        if idx == 0 and c_start > 0.01:
            pre_sig = mm.depth_blur_sigma("subject", cue["from_pos"], max_sigma=max_sig) * scale_ref
            if pre_sig >= 0.35:
                segments.append((0.0, c_start, pre_sig))

        # Smooth 5-bin ramp during transition [c_start, c_end]
        if c_end > c_start + 1e-4:
            bins = 5
            dt = (c_end - c_start) / bins
            for b in range(bins):
                b0 = c_start + b * dt
                b1 = c_start + (b + 1) * dt
                u = (b + 0.5) / bins
                pos = mm.interpolate_focus_plane(cue["from_pos"], cue["to_pos"], u)
                sig = mm.depth_blur_sigma("subject", pos, max_sigma=max_sig) * scale_ref
                if sig >= 0.35:
                    segments.append((b0, b1, sig))

        # Hold until next cue start (or cue hold_end or total_dur)
        next_start = float(cues[idx + 1]["start"]) if idx + 1 < len(cues) else total_dur
        hold_until = min(next_start, float(cue["hold_end"])) if cue.get("hold_end") is not None else next_start
        if hold_until > c_end + 1e-3:
            hold_sig = mm.depth_blur_sigma("subject", cue["to_pos"], max_sigma=max_sig) * scale_ref
            if hold_sig >= 0.35:
                segments.append((c_end, hold_until, hold_sig))

        cursor = max(c_end, hold_until)

    for s0, s1, sig in segments:
        filters.append(f"gblur=sigma={sig:.2f}:steps=2:enable='between(t,{s0:.4f},{s1:.4f})'")
    return filters


def _collect_font_css(plan: Dict[str, Any], explicit_font_css: Optional[str]) -> str:
    if explicit_font_css:
        return explicit_font_css
    if _typography is not None and hasattr(_typography, "css_font_faces"):
        names = set()
        for ov in plan["overlays"]:
            for k in ("font", "emphasisFont", "bodyFont"):
                if ov.get(k):
                    names.add(str(ov[k]))
        if plan["typography"].get("font"):
            names.add(str(plan["typography"]["font"]))
        if names:
            try:
                return str(_typography.css_font_faces(sorted(names)))
            except Exception:
                pass
    return ""


# ---------------------------------------------------------------------------
# Sprite Baking (Single Warm Chromium Batch)
# ---------------------------------------------------------------------------
def _bake_sprites(
    overlays: List[Dict[str, Any]],
    width: int,
    height: int,
    font_css: str,
    light_sample: Optional[Dict[str, Any]],
    work_dir: Path,
    dpr: int = 1,
) -> Dict[str, Dict[str, Any]]:
    """Invoke `sprite_baker.cjs` once for all overlays and load resulting metadata."""
    if not overlays:
        return {}

    work_dir = Path(work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = work_dir / "sprite_manifest.json"
    out_dir = work_dir / "sprites"
    light_theme = None
    if light_sample:
        light_theme = {
            "white": light_sample.get("graphic_white_hex", "#f5f2ec"),
            "black": light_sample.get("graphic_black_hex", "#161514"),
        }

    manifest = {
        "width": width,
        "height": height,
        "deviceScaleFactor": dpr,
        "fontCss": font_css,
        "lightTheme": light_theme,
        "sprites": overlays,
    }
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")

    cmd = [_node_bin(), str(SPRITE_BAKER), str(manifest_path), str(out_dir)]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    if res.returncode != 0:
        raise RuntimeError(
            f"sprite_baker.cjs failed (exit {res.returncode}): {(res.stderr or res.stdout)[-1500:]}"
        )
    baked_json = out_dir / "baked.json"
    if not baked_json.is_file():
        raise RuntimeError("sprite_baker.cjs did not write baked.json")
    data = json.loads(baked_json.read_text(encoding="utf-8"))
    return data.get("sprites", {})


# ---------------------------------------------------------------------------
# Overlay Motion Evaluation & Fast Pillow Compositor
# ---------------------------------------------------------------------------
def _eval_overlay_transform(
    layer: Dict[str, Any],
    t: float,
    width: int,
    height: int,
    fps: float,
    focus_state: Optional[Tuple[float, float, bool]] = None,
) -> Optional[Dict[str, Any]]:
    """Compute exact analytical transform + velocity `(vx, vy)` for one overlay at time `t`."""
    start = layer["start"]
    end = layer["end"]
    if t < start or t >= end:
        return None

    dur = max(0.04, end - start)
    local_t = t - start
    scale_ref = min(width, height) / 1080.0
    ltype = layer.get("type", "text")

    # Defaults tuned for crisp editorial feel (asymmetric exits 45-50% faster)
    default_enter = 0.26 if ltype in CARD_LAYER_TYPES else 0.20
    enter_dur = float(layer.get("enterDuration", default_enter))
    exit_dur_raw = layer.get("exitDuration")
    exit_dur = float(exit_dur_raw) if exit_dur_raw is not None else mm.asymmetric_exit_duration(enter_dur)

    spring_name = layer.get("spring")
    if spring_name is None:
        if ltype in ("glassStat", "calloutFrame", "rtlChecklist", "lowerThird", "stackTag", "progressBar", "deviceMockup", "chatMessage", "dataChart"):
            spring_name = "snappy_card"
        elif ltype in ("depthTitle", "glassArch", "paperQuote", "hairlineFrame"):
            spring_name = "editorial_settle"
        elif layer.get("bankMotion") in ("rubberPop", "wordDrop"):
            spring_name = "kinetic_pop"

    env = mm.asymmetric_envelope(
        local_t,
        dur,
        enter_duration=enter_dur,
        exit_duration=exit_dur,
        spring_preset=spring_name,
    )

    enter_p = float(env["enter_p"])
    enter_v = float(env["enter_v"])
    exit_p = float(env["exit_p"])
    exit_v = float(env["exit_v"])
    alpha = float(env["alpha"]) * float(layer.get("opacity", 1.0))
    settled = bool(env["settled"])

    # Optional Disney anticipation pullback during entrance
    if layer.get("anticipation") and env["phase"] == "enter" and enter_dur > 1e-4:
        pullback = float(layer["anticipation"]) if isinstance(layer["anticipation"], (int, float)) and not isinstance(layer["anticipation"], bool) else 0.10
        u_in = mm.clamp(local_t / enter_dur, 0.0, 1.0)
        enter_p = mm.anticipation_ease(u_in, pullback=pullback)

    dx = 0.0
    dy = 0.0
    vx = 0.0
    vy = 0.0
    scale = 1.0
    rot = float(layer.get("rotation", 0.0))
    blur = 0.0

    bank = layer.get("bankMotion")
    motion = layer.get("motion", "plain")

    if bank == "riseUp":
        travel = 54.0 * scale_ref
        dy = (1.0 - enter_p) * travel - exit_p * travel * 0.45
        vy = -enter_v * travel - exit_v * travel * 0.45
    elif bank == "wordDrop":
        travel = 68.0 * scale_ref
        dy = -(1.0 - enter_p) * travel
        vy = enter_v * travel
    elif bank == "rubberPop":
        scale = 0.72 + 0.28 * enter_p - 0.14 * exit_p
    elif bank == "blurIn":
        scale = 1.0 + 0.08 * (1.0 - enter_p)
        blur = max(0.0, (1.0 - enter_p) * 10.0 * scale_ref)
    elif ltype in ("glassStat", "calloutFrame", "rtlChecklist", "paperQuote", "progressBar", "chatMessage", "dataChart"):
        # Crisp upward editorial slide + micro-scale settle; fast exit slide
        travel_y = 46.0 * scale_ref
        dy = (1.0 - enter_p) * travel_y - exit_p * (travel_y * 0.55)
        vy = -enter_v * travel_y - exit_v * (travel_y * 0.55)
        scale = 0.94 + 0.06 * enter_p - 0.04 * exit_p
    elif ltype == "hairlineFrame":
        # Clean editorial hairline glide with crisp registration settle
        travel_y = 40.0 * scale_ref
        dy = (1.0 - enter_p) * travel_y - exit_p * (travel_y * 0.55)
        vy = -enter_v * travel_y - exit_v * (travel_y * 0.55)
        scale = 0.96 + 0.04 * enter_p - 0.03 * exit_p
    elif ltype == "deviceMockup":
        # Smooth organic arc-tinted hardware lift + tactile settle
        travel_y = 62.0 * scale_ref
        arc_px = float(layer.get("arcPx", 16.0)) * scale_ref
        if env["phase"] == "enter":
            u_arc = mm.clamp(enter_p, 0.0, 1.0)
            ax_cur, ay_cur = mm.arc_position(0.0, travel_y, 0.0, 0.0, u_arc, arc_px=arc_px)
            dx = ax_cur
            dy = ay_cur
        else:
            dy = -exit_p * (travel_y * 0.60)
        vy = -enter_v * travel_y - exit_v * (travel_y * 0.60)
        scale = 0.92 + 0.08 * enter_p - 0.05 * exit_p
    elif ltype == "lowerThird":
        # RTL slide from right edge
        travel_x = 74.0 * scale_ref
        dx = (1.0 - enter_p) * travel_x + exit_p * (travel_x * 0.6)
        vx = -enter_v * travel_x + exit_v * (travel_x * 0.6)
    elif ltype in ("depthTitle", "glassArch"):
        travel_y = 36.0 * scale_ref
        dy = (1.0 - enter_p) * travel_y
        vy = -enter_v * travel_y
        scale = 0.96 + 0.04 * enter_p
    elif ltype == "caption_phrase":
        # Restrained lift on phrase appearance (anti-slop: never violent bouncing!)
        travel_y = 14.0 * scale_ref
        dy = (1.0 - enter_p) * travel_y
        vy = -enter_v * travel_y
        scale = 0.98 + 0.02 * enter_p
    elif motion in ("pop", "kinetic"):
        scale = 0.85 + 0.15 * enter_p - 0.08 * exit_p
        travel_y = 26.0 * scale_ref
        dy = (1.0 - enter_p) * travel_y
        vy = -enter_v * travel_y
    elif motion == "blur":
        blur = max(0.0, (1.0 - enter_p) * 8.0 * scale_ref)

    # Optional Disney volume-preserving squash & stretch driven by analytical velocity
    scale_x = max(0.05, scale)
    scale_y = max(0.05, scale)
    if layer.get("squashStretch"):
        ss_max = float(layer["squashStretch"]) if isinstance(layer["squashStretch"], (int, float)) and not isinstance(layer["squashStretch"], bool) else 0.10
        speed_px = math.hypot(vx, vy)
        axis = "x" if abs(vx) > abs(vy) else "y"
        sx_ss, sy_ss = mm.squash_stretch(speed_px / max(1.0, 1200.0 * scale_ref), max_amount=ss_max, axis=axis)
        scale_x *= sx_ss
        scale_y *= sy_ss

    # Smooth rack-focus optical depth blur across behind_subject / subject / foreground planes
    if focus_state is not None:
        focus_pos, focus_max_sigma, focus_moving = focus_state
        layer_plane = str(layer.get("zPlane") or "foreground")
        d_sig = mm.depth_blur_sigma(layer_plane, focus_pos, max_sigma=focus_max_sigma) * scale_ref
        if d_sig > 0.05:
            blur += d_sig
        if focus_moving:
            settled = False

    # Optional subtle continuous handheld float on cards
    drift_cfg = layer.get("handheldDrift")
    if drift_cfg:
        if isinstance(drift_cfg, dict):
            amp = float(drift_cfg.get("amp_pct", 0.18))
            freq = float(drift_cfg.get("freq_hz", 0.30))
        else:
            amp, freq = 0.18, 0.30
        ddx_pct, ddy_pct, drot = mm.drift_xy_rot(t, amp_pct=amp, freq_hz=freq, seed=layer["id"])
        dx += (ddx_pct / 100.0) * width
        dy += (ddy_pct / 100.0) * height
        rot += drot
        settled = False

    # Active karaoke/caption word index & smooth deterministic blend
    words = layer.get("words") or layer.get("karaoke") or []
    word_idx = -1
    word_blend = 1.0
    if words:
        for wi, w in enumerate(words):
            ws = float(w.get("start", -1.0))
            we = float(w.get("end", -1.0))
            if ws <= t < we:
                word_idx = wi
                fade_span = min(0.055, max(0.015, (we - ws) * 0.25))
                if (t - ws) < fade_span:
                    word_blend = mm.clamp((t - ws) / fade_span, 0.0, 1.0)
                    settled = False
                break

    cx = (float(layer["x"]) / 100.0) * width + dx
    cy = (float(layer["y"]) / 100.0) * height + dy

    return {
        "cx": cx,
        "cy": cy,
        "vx": vx,
        "vy": vy,
        "scale": max(0.05, scale),
        "scale_x": scale_x,
        "scale_y": scale_y,
        "rotation": rot,
        "alpha": mm.clamp(alpha, 0.0, 1.0),
        "blur": blur,
        "word_idx": word_idx,
        "word_blend": word_blend,
        "settled": settled,
        "directional_blur": bool(layer.get("directionalBlur", ltype in CARD_LAYER_TYPES)),
    }


def _compute_dirty_band(
    prepared: List[Dict[str, Any]],
    width: int,
    height: int,
    only_glass: bool = False,
) -> Optional[Tuple[int, int, int, int]]:
    """Compute minimal even-aligned union rectangle `(x0, y0, rw, rh)` covering all transforms."""
    items = [p for p in prepared if (p["mask_img"] is not None if only_glass else True)]
    if not items:
        return None

    scale_ref = min(width, height) / 1080.0
    margin = math.ceil(110.0 * scale_ref)
    x_min = float(width)
    y_min = float(height)
    x_max = 0.0
    y_max = 0.0

    for p in items:
        cx = (float(p["layer"]["x"]) / 100.0) * width
        cy = (float(p["layer"]["y"]) / 100.0) * height
        w_s, h_s = p["base_img"].size
        ax, ay = p["anchor"]
        # Worst-case expansion from spring overshoot (1.15x) + rotation diagonal + travel margin
        max_half_w = max(ax, w_s - ax) * 1.18 + margin
        max_half_h = max(ay, h_s - ay) * 1.18 + margin
        x_min = min(x_min, cx - max_half_w)
        y_min = min(y_min, cy - max_half_h)
        x_max = max(x_max, cx + max_half_w)
        y_max = max(y_max, cy + max_half_h)

    x0 = max(0, int(math.floor(x_min / 2.0)) * 2)
    y0 = max(0, int(math.floor(y_min / 2.0)) * 2)
    x1 = min(width, int(math.ceil(x_max / 2.0)) * 2)
    y1 = min(height, int(math.ceil(y_max / 2.0)) * 2)
    rw = _even(max(2, x1 - x0))
    rh = _even(max(2, y1 - y0))
    if x0 + rw > width:
        x0 = max(0, _even(width - rw))
    if y0 + rh > height:
        y0 = max(0, _even(height - rh))
    return x0, y0, min(rw, width - x0), min(rh, height - y0)


def _apply_alpha(img: Image.Image, alpha: float) -> Image.Image:
    if alpha >= 0.999:
        return img
    if img.mode == "L":
        lut = [int(round(v * alpha)) for v in range(256)]
        return img.point(lut)
    out = img.copy()
    lut = [int(round(v * alpha)) for v in range(256)]
    out.putalpha(out.getchannel("A").point(lut))
    return out


def _transform_sprite(
    img: Image.Image,
    anchor: Tuple[float, float],
    tr: Dict[str, Any],
    fps: float,
    is_mask: bool = False,
) -> Tuple[Image.Image, float, float]:
    """Apply scale, rotation, directional motion blur, Gaussian blur, and alpha."""
    cur = img
    ax, ay = anchor
    sc_x = float(tr.get("scale_x", tr["scale"]))
    sc_y = float(tr.get("scale_y", tr["scale"]))
    if abs(sc_x - 1.0) > 0.0005 or abs(sc_y - 1.0) > 0.0005:
        nw = max(1, int(round(cur.width * sc_x)))
        nh = max(1, int(round(cur.height * sc_y)))
        cur = cur.resize((nw, nh), Image.Resampling.BILINEAR if is_mask else Image.Resampling.LANCZOS)
        ax *= sc_x
        ay *= sc_y

    rot = tr["rotation"]
    if abs(rot) > 0.01:
        cur = cur.rotate(-rot, resample=Image.Resampling.BICUBIC, expand=True)
        ax = cur.width / 2.0
        ay = cur.height / 2.0

    if not is_mask and tr["directional_blur"]:
        blurred, pad_x, pad_y = mm.directional_motion_blur(
            cur,
            tr["vx"],
            tr["vy"],
            fps=fps,
            samples=5,
            velocity_threshold=180.0,
            shutter_angle=180.0,
            expand=True,
        )
        cur = blurred
        ax += pad_x
        ay += pad_y

    if not is_mask and tr["blur"] > 0.15:
        cur = cur.filter(ImageFilter.GaussianBlur(radius=tr["blur"]))

    if tr["alpha"] < 0.999:
        cur = _apply_alpha(cur, tr["alpha"])

    return cur, ax, ay


def _composite_overlay_frame(
    prepared: List[Dict[str, Any]],
    t: float,
    width: int,
    height: int,
    fps: float,
    band: Tuple[int, int, int, int],
    glass_band: Optional[Tuple[int, int, int, int]],
    overlay_cache: Dict[Any, bytes],
    mask_cache: Dict[Any, bytes],
    stats: Dict[str, int],
    focus_state: Optional[Tuple[float, float, bool]] = None,
) -> Tuple[bytes, Optional[bytes]]:
    """Composite one frame of RGBA overlay bytes and optional 1-channel `gray` glass mask bytes."""
    ox0, oy0, ow, oh = band
    active: List[Tuple[Dict[str, Any], Dict[str, Any]]] = []
    all_settled = True
    key_parts = []

    for p in prepared:
        tr = _eval_overlay_transform(p["layer"], t, width, height, fps, focus_state=focus_state)
        if tr is None or tr["alpha"] <= 0.002:
            continue
        active.append((p, tr))
        if not tr["settled"]:
            all_settled = False
        blur_key = round(float(tr["blur"]), 1)
        key_parts.append((p["layer"]["id"], tr["word_idx"], blur_key))

    cache_key = tuple(key_parts)
    if all_settled and cache_key in overlay_cache:
        if glass_band is None or cache_key in mask_cache:
            stats["steady_hits"] += 1
            return overlay_cache[cache_key], (mask_cache[cache_key] if glass_band else None)

    stats["steady_misses"] += 1
    if not active:
        empty_ov = overlay_cache.setdefault((), bytes(ow * oh * 4))
        empty_mk = mask_cache.setdefault((), bytes(glass_band[2] * glass_band[3])) if glass_band else None
        return empty_ov, empty_mk

    canvas = Image.new("RGBA", (ow, oh), (0, 0, 0, 0))
    mask_canvas = Image.new("L", (glass_band[2], glass_band[3]), 0) if glass_band else None

    for p, tr in active:
        states = p["state_imgs"]
        if states:
            wi = tr["word_idx"]
            if wi >= 0 and (wi + 1) < len(states):
                src_img = states[wi + 1]
                if tr["word_blend"] < 0.999:
                    src_img = Image.blend(states[0], src_img, tr["word_blend"])
            else:
                src_img = states[0]
        else:
            src_img = p["base_img"]

        sp, ax, ay = _transform_sprite(src_img, p["anchor"], tr, fps, is_mask=False)
        px = int(round(tr["cx"] - ax - ox0))
        py = int(round(tr["cy"] - ay - oy0))
        # Clamp/clip paste safely onto canvas
        if px + sp.width > 0 and py + sp.height > 0 and px < ow and py < oh:
            sx0 = max(0, -px)
            sy0 = max(0, -py)
            dx0 = max(0, px)
            dy0 = max(0, py)
            cw = min(sp.width - sx0, ow - dx0)
            ch = min(sp.height - sy0, oh - dy0)
            if cw > 0 and ch > 0:
                crop = sp if (sx0 == 0 and sy0 == 0 and cw == sp.width and ch == sp.height) else sp.crop((sx0, sy0, sx0 + cw, sy0 + ch))
                canvas.alpha_composite(crop, (dx0, dy0))

        # Synchronized animated frosted-glass 1-channel mask frame!
        if mask_canvas is not None and p["mask_img"] is not None and glass_band is not None:
            gx0, gy0, gw, gh = glass_band
            msp, max_x, max_y = _transform_sprite(p["mask_img"], p["anchor"], tr, fps, is_mask=True)
            mpx = int(round(tr["cx"] - max_x - gx0))
            mpy = int(round(tr["cy"] - max_y - gy0))
            if mpx + msp.width > 0 and mpy + msp.height > 0 and mpx < gw and mpy < gh:
                sx0 = max(0, -mpx)
                sy0 = max(0, -mpy)
                dx0 = max(0, mpx)
                dy0 = max(0, mpy)
                cw = min(msp.width - sx0, gw - dx0)
                ch = min(msp.height - sy0, gh - dy0)
                if cw > 0 and ch > 0:
                    mcrop = msp if (sx0 == 0 and sy0 == 0 and cw == msp.width and ch == msp.height) else msp.crop((sx0, sy0, sx0 + cw, sy0 + ch))
                    # Max-composite overlapping masks cleanly
                    region = mask_canvas.crop((dx0, dy0, dx0 + cw, dy0 + ch))
                    if region.getbbox() is None:
                        mask_canvas.paste(mcrop, (dx0, dy0))
                    else:
                        from PIL import ImageChops
                        mask_canvas.paste(ImageChops.lighter(region, mcrop), (dx0, dy0))

    raw_ov = canvas.tobytes()
    raw_mk = mask_canvas.tobytes() if mask_canvas is not None else None

    if all_settled:
        overlay_cache[cache_key] = raw_ov
        if len(overlay_cache) > 16:
            first_k = next(k for k in overlay_cache if k != ())
            overlay_cache.pop(first_k, None)
        if raw_mk is not None:
            mask_cache[cache_key] = raw_mk
            if len(mask_cache) > 16:
                first_k = next(k for k in mask_cache if k != ())
                mask_cache.pop(first_k, None)

    return raw_ov, raw_mk


# ---------------------------------------------------------------------------
# Plane 1 (Video & FX) + Plane 2 (Audio Bus) FFmpeg Filtergraph Builder
# ---------------------------------------------------------------------------
def _camera_filter_expr(
    cam: Dict[str, Any],
    width: int,
    height: int,
    out_dur: float,
    seed: int,
    use_coreimage: bool = True,
) -> Optional[str]:
    """Build smooth Apple Metal CoreImage or 2x-oversampled sub-pixel camera filter (NO zoompan!)."""
    mode = str(cam.get("mode") or "static")
    if mode in ("static", "none", ""):
        return None

    ax = mm.clamp(float(cam.get("anchorX", 0.5)), 0.0, 1.0)
    ay = mm.clamp(float(cam.get("anchorY", 0.35)), 0.0, 1.0)  # eye-line biased default

    if mode == "punchIn":
        sc = max(1.01, min(1.6, float(cam.get("scale", 1.12))))
        if use_coreimage:
            # CoreImage affine transform uses bottom-left origin (Y inverted vs top-left)
            tx = (1.0 - sc) * ax * width
            ty = (1.0 - sc) * (1.0 - ay) * height
            return (
                f"format=rgba,"
                f"coreimage=filter='CIAffineTransform@inputTransform={sc:.6f} 0 0 {sc:.6f} {tx:.3f} {ty:.3f}':"
                f"output_rect='0 0 {width} {height}',"
                f"format=yuv420p"
            )
        # Clean software fallback
        sw = _even(width * sc)
        sh = _even(height * sc)
        cx = int(round((sw - width) * ax))
        cy = int(round((sh - height) * ay))
        return f"scale={sw}:{sh}:flags=lanczos,crop={width}:{height}:{cx}:{cy}"

    # Smooth animated pushIn / pullOut / handheld drift via 2x oversampled sub-pixel crop
    dur_safe = max(0.25, out_dur)
    oversample = 2
    ow = width * oversample
    oh = height * oversample

    drift_amp = float(cam.get("driftAmp", 0.0042 if mode == "handheld" else 0.0022))
    drift_hz = float(cam.get("driftHz", 0.28))
    p1 = (seed * 1.37 + 0.4) % math.tau
    p2 = (seed * 2.19 + 1.1) % math.tau
    p3 = (seed * 3.07 + 2.3) % math.tau

    if mode == "pushIn":
        s0 = 1.03
        s1 = max(1.06, min(1.35, float(cam.get("scale", 1.10))))
        # Cubic ease-out scale expression: s0 + (s1-s0)*(1 - (1 - min(1, t/D))^3)
        s_expr = f"({s0:.4f}+{s1 - s0:.4f}*(1-pow(1-min(1\\,t/{dur_safe:.4f})\\,3)))"
    elif mode == "pullOut":
        s0 = max(1.06, min(1.35, float(cam.get("scale", 1.10))))
        s1 = 1.03
        s_expr = f"({s0:.4f}-{s0 - s1:.4f}*(1-pow(1-min(1\\,t/{dur_safe:.4f})\\,3)))"
    else:
        # Organic 2-octave handheld drift with 4% overscan so edges never flash black
        s_expr = f"{max(1.04, float(cam.get('scale', 1.045))):.4f}"

    # 2-octave sinusoidal drift in oversampled pixel coords
    f1 = math.tau * drift_hz
    f2 = math.tau * (drift_hz * 3.0357)
    dx_expr = f"({drift_amp * 0.78:.6f}*{ow}*sin({f1:.5f}*t+{p1:.3f})+{drift_amp * 0.22:.6f}*{ow}*sin({f2:.5f}*t+{p2:.3f}))"
    dy_expr = f"({drift_amp * 0.78:.6f}*{oh}*sin({f1 * 0.873:.5f}*t+{p2:.3f})+{drift_amp * 0.22:.6f}*{oh}*cos({f2 * 1.117:.5f}*t+{p3:.3f}))"

    crop_x = f"min(iw-{ow}\\,max(0\\,(iw-{ow})*{ax:.4f}+{dx_expr}))"
    crop_y = f"min(ih-{oh}\\,max(0\\,(ih-{oh})*{ay:.4f}+{dy_expr}))"

    return (
        f"scale=w='max({ow}\\,trunc({ow}*{s_expr}/2)*2)':"
        f"h='max({oh}\\,trunc({oh}*{s_expr}/2)*2)':eval=frame:flags=bilinear,"
        f"crop={ow}:{oh}:x='{crop_x}':y='{crop_y}':exact=1,"
        f"scale={width}:{height}:flags=bilinear"
    )


def _atempo_chain(speed: float) -> str:
    """Decompose arbitrary speed factor into valid FFmpeg `atempo` stages in [0.5, 2.0]."""
    if abs(speed - 1.0) < 1e-4:
        return ""
    stages = []
    rem = speed
    while rem > 2.0:
        stages.append("atempo=2.0")
        rem /= 2.0
    while rem < 0.5:
        stages.append("atempo=0.5")
        rem /= 0.5
    stages.append(f"atempo={rem:.6f}")
    return ",".join(stages)


def _pipe_writer_worker(fd: int, q: "queue.Queue[Optional[bytes]]", errors: List[BaseException]) -> None:
    try:
        with os.fdopen(fd, "wb", buffering=0) as f:
            while True:
                chunk = q.get()
                if chunk is None:
                    break
                f.write(chunk)
    except BrokenPipeError:
        pass
    except BaseException as exc:
        errors.append(exc)


def render_work(
    work_spec: Dict[str, Any],
    out_mp4: os.PathLike | str,
    width: int = 1080,
    height: int = 1920,
    fps: int = 30,
    data_dir: Optional[os.PathLike | str] = None,
    font_css: Optional[str] = None,
    vision_matte_fn: Optional[Callable[[Dict[str, Any]], Optional[os.PathLike | str]]] = None,
    progress_cb: Optional[Callable[[Dict[str, Any]], None]] = None,
    codec: str = "h264",
    use_coreimage: bool = True,
) -> Dict[str, Any]:
    """Render a Timeline v2 or legacy v1 work spec into an encoded MP4 using the
    Apple Silicon Split-Plane Hybrid Compositor.

    Returns detailed render metrics dict including elapsed timings and cache hits.
    """
    t_total_start = time.monotonic()
    width = _even(width)
    height = _even(height)
    fps = max(1, int(round(fps)))
    out_path = Path(out_mp4).expanduser().resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)

    cache_root, temp_cache_handle = _resolve_cache_root(data_dir)
    job_tmp = tempfile.TemporaryDirectory(prefix="sadeq-job-", dir=str(cache_root / ".render-cache" if (cache_root / ".render-cache").exists() else cache_root))
    job_dir = Path(job_tmp.name)

    def emit(phase: str, progress: float, **extra: Any) -> None:
        if progress_cb:
            progress_cb({"phase": phase, "progress": round(progress, 1), **extra})

    try:
        t0 = time.monotonic()
        emit("prepare", 2.0)
        plan = _normalize_work_spec(work_spec, width, height, fps)
        clips = plan["clips"]
        v2_clips = plan["v2_clips"]
        overlays = plan["overlays"]
        audio_tracks = plan["audio_tracks"]
        film_finish = plan["film_finish"]
        total_dur = plan["total_duration"]
        total_frames = plan["total_frames"]

        # Sample real footage light floor/white point for optical graphic cohesion
        light_sample = None
        if film_finish.get("matchWhiteBalance", True) and clips:
            c0 = clips[0]
            sample_t = c0["start"] + min(0.5, c0["src_duration"] * 0.35)
            light_sample = sample_footage_light(c0["path"], t=sample_t)
        t_probe = time.monotonic() - t0

        # Resolve optional Apple Vision subject matte & head bounding-box BEFORE sprite baking
        # so behind-subject depthTitle layers receive real headBox coordinates for Arabic Kashida head-gap!
        has_behind_overlays = any(ov.get("zPlane") == "behind_subject" for ov in overlays)
        need_detected_head_box = any(
            ov.get("type") == "depthTitle"
            and ov.get("zPlane") == "behind_subject"
            and not ov.get("headBox")
            and ov.get("headGap") is not False
            for ov in overlays
        )
        depth_matte_path: Optional[Path] = None
        detected_head_box: Optional[Dict[str, Any]] = None
        if (has_behind_overlays or need_detected_head_box) and clips:
            c0 = clips[0]
            if has_behind_overlays and vision_matte_fn is not None:
                res_m = vision_matte_fn(
                    {
                        "src_path": c0["path"],
                        "start": c0["start"],
                        "end": c0["end"],
                        "width": width,
                        "height": height,
                        "fps": fps,
                        "data_dir": str(cache_root),
                    }
                )
                if isinstance(res_m, dict):
                    mp = res_m.get("matte_path")
                    if mp and Path(mp).is_file():
                        depth_matte_path = Path(mp)
                    if isinstance(res_m.get("head_box"), dict):
                        detected_head_box = dict(res_m["head_box"])
                elif res_m and Path(res_m).is_file():
                    depth_matte_path = Path(res_m)
            elif has_behind_overlays and _vision_cutout is not None and hasattr(_vision_cutout, "is_available"):
                try:
                    if _vision_cutout.is_available():
                        mres = _vision_cutout.generate_alpha_matte(
                            c0["path"],
                            c0["start"],
                            c0["end"],
                            data_dir=cache_root,
                            width=width,
                            height=height,
                            fps=fps,
                        )
                        if mres and mres.get("matte_path") and Path(mres["matte_path"]).is_file():
                            depth_matte_path = Path(mres["matte_path"])
                        if mres and isinstance(mres.get("head_box"), dict):
                            detected_head_box = dict(mres["head_box"])
                except Exception:
                    depth_matte_path = None

            if need_detected_head_box and detected_head_box is None and _vision_cutout is not None and hasattr(_vision_cutout, "detect_head_box"):
                try:
                    if _vision_cutout.is_available():
                        detected_head_box = _vision_cutout.detect_head_box(
                            c0["path"],
                            c0["start"],
                            c0["end"],
                            data_dir=cache_root,
                        )
                except Exception:
                    detected_head_box = None

        if detected_head_box is not None:
            for ov in overlays:
                if (
                    ov.get("type") == "depthTitle"
                    and ov.get("zPlane") == "behind_subject"
                    and not ov.get("headBox")
                    and ov.get("headGap") is not False
                ):
                    ov["headBox"] = detected_head_box

        # Bake all overlay sprites once via warm headless Chromium
        t_bake_start = time.monotonic()
        emit("bake", 10.0)
        resolved_font_css = _collect_font_css(plan, font_css)
        baked_map = _bake_sprites(
            overlays,
            width=width,
            height=height,
            font_css=resolved_font_css,
            light_sample=light_sample,
            work_dir=job_dir,
            dpr=1,
        )
        t_bake = time.monotonic() - t_bake_start

        # Partition prepared sprites into behind-subject vs front planes
        behind_prepared: List[Dict[str, Any]] = []
        front_prepared: List[Dict[str, Any]] = []
        for ov in overlays:
            bm = baked_map.get(ov["id"])
            if not bm:
                continue
            base_img = Image.open(bm["path"]).convert("RGBA")
            state_imgs = [Image.open(sp).convert("RGBA") for sp in bm["states"]] if bm.get("states") else None
            mask_img = Image.open(bm["maskPath"]).convert("L") if bm.get("maskPath") else None
            item = {
                "layer": ov,
                "base_img": base_img,
                "state_imgs": state_imgs,
                "mask_img": mask_img,
                "anchor": (float(bm["anchorX"]), float(bm["anchorY"])),
            }
            if ov.get("zPlane") == "behind_subject":
                behind_prepared.append(item)
            else:
                front_prepared.append(item)

        if behind_prepared and depth_matte_path is None:
            # Graceful fallback: render behind layers cleanly on foreground plane
            front_prepared = behind_prepared + front_prepared
            behind_prepared = []

        # Compute minimal dirty bounding boxes for overlay & glass mask pipes
        front_band = _compute_dirty_band(front_prepared, width, height, only_glass=False)
        glass_band = _compute_dirty_band(front_prepared, width, height, only_glass=True)
        behind_band = _compute_dirty_band(behind_prepared, width, height, only_glass=False) if behind_prepared else None

        # Pre-generate procedural finishing assets as needed
        need_light_leak = any(c["transitionOut"]["preset"] == "lightLeak" for c in clips[:-1])
        light_leak_dur = max(
            (c["transitionOut"]["duration"] for c in clips[:-1] if c["transitionOut"]["preset"] == "lightLeak"),
            default=0.4,
        )
        light_leak_path = (
            pa.ensure_light_leak(cache_root, width=width, height=height, duration=max(0.3, light_leak_dur), fps=fps)
            if need_light_leak
            else None
        )

        grain_opacity = float(film_finish.get("grainOpacity", 0.0))
        grain_path = (
            pa.ensure_grain_plate(cache_root, width=width, height=height, duration=3.0, fps=fps)
            if grain_opacity > 0.005
            else None
        )

        # Build FFmpeg inputs & filter_complex
        cmd: List[str] = ["ffmpeg", "-nostdin", "-v", "error", "-y"]
        filter_parts: List[str] = []
        input_idx = 0
        pass_fds: List[int] = []
        pipe_writers: List[Tuple[threading.Thread, "queue.Queue[Optional[bytes]]"]] = []
        pipe_errors: List[BaseException] = []

        # 1. A-roll clip video inputs
        clip_v_inputs: List[int] = []
        for c in clips:
            # Use hardware decode when non-HDR for Apple Silicon Media Engine speed
            if not c["meta"]["hdr"]:
                cmd.extend(["-hwaccel", "videotoolbox"])
            cmd.extend(["-ss", f"{c['start']:.4f}", "-t", f"{c['src_duration'] + 0.05:.4f}", "-i", c["path"]])
            clip_v_inputs.append(input_idx)
            input_idx += 1

        # 2. V2 B-roll / PiP inputs
        v2_inputs: List[int] = []
        for vc in v2_clips:
            if not vc["meta"]["hdr"]:
                cmd.extend(["-hwaccel", "videotoolbox"])
            cmd.extend(["-ss", f"{vc['start']:.4f}", "-t", f"{vc['duration'] + 0.05:.4f}", "-i", vc["path"]])
            v2_inputs.append(input_idx)
            input_idx += 1

        # 3. Light-leak matte input (if needed)
        leak_idx: Optional[int] = None
        if light_leak_path is not None:
            cmd.extend(["-i", str(light_leak_path)])
            leak_idx = input_idx
            input_idx += 1

        # 4. Vision subject matte input (if behind-subject depth pass active)
        matte_idx: Optional[int] = None
        if depth_matte_path is not None:
            cmd.extend(["-i", str(depth_matte_path)])
            matte_idx = input_idx
            input_idx += 1

        # 5. Behind-subject RGBA pipe (optional via pass_fds)
        behind_pipe_idx: Optional[int] = None
        behind_q: Optional["queue.Queue[Optional[bytes]]"] = None
        if behind_band is not None:
            br_fd, bw_fd = os.pipe()
            pass_fds.append(br_fd)
            behind_q = queue.Queue()
            bt = threading.Thread(target=_pipe_writer_worker, args=(bw_fd, behind_q, pipe_errors), daemon=True)
            pipe_writers.append((bt, behind_q))
            cmd.extend([
                "-f", "rawvideo", "-pixel_format", "rgba",
                "-video_size", f"{behind_band[2]}x{behind_band[3]}",
                "-framerate", str(fps),
                "-i", f"pipe:{br_fd}",
            ])
            behind_pipe_idx = input_idx
            input_idx += 1

        # 6. Animated frosted-glass 1-channel `gray` mask pipe (via pass_fds)
        mask_pipe_idx: Optional[int] = None
        mask_q: Optional["queue.Queue[Optional[bytes]]"] = None
        if glass_band is not None:
            mr_fd, mw_fd = os.pipe()
            pass_fds.append(mr_fd)
            mask_q = queue.Queue()
            mt = threading.Thread(target=_pipe_writer_worker, args=(mw_fd, mask_q, pipe_errors), daemon=True)
            pipe_writers.append((mt, mask_q))
            cmd.extend([
                "-f", "rawvideo", "-pixel_format", "gray",
                "-video_size", f"{glass_band[2]}x{glass_band[3]}",
                "-framerate", str(fps),
                "-i", f"pipe:{mr_fd}",
            ])
            mask_pipe_idx = input_idx
            input_idx += 1

        # 7. Plane 3 main overlay RGBA pipe (stdin = pipe:0)
        overlay_pipe_idx: Optional[int] = None
        if front_band is not None:
            cmd.extend([
                "-f", "rawvideo", "-pixel_format", "rgba",
                "-video_size", f"{front_band[2]}x{front_band[3]}",
                "-framerate", str(fps),
                "-i", "pipe:0",
            ])
            overlay_pipe_idx = input_idx
            input_idx += 1

        # 8. Looping 35mm film grain plate input
        grain_idx: Optional[int] = None
        if grain_path is not None:
            cmd.extend(["-stream_loop", "-1", "-i", str(grain_path)])
            grain_idx = input_idx
            input_idx += 1

        # 9. Dedicated audio inputs for J/L-cut clips, Voiceover, Music, SFX
        clip_a_inputs: List[Tuple[Dict[str, Any], int, float, float]] = []
        for c in clips:
            if c["mute"] or not c["meta"]["has_audio"]:
                continue
            lead_s = max(0.0, c["audioLeadMs"] / 1000.0)
            lag_s = max(0.0, c["audioLagMs"] / 1000.0)
            # Clamp J/L bounds inside actual source file duration & timeline >= 0
            eff_lead = min(lead_s, c["start"], c["timeline_start"])
            eff_lag = min(lag_s, max(0.0, c["meta"]["duration"] - c["end"]))
            a_src_start = c["start"] - eff_lead
            a_src_dur = c["src_duration"] + eff_lead + eff_lag
            a_tl_start = max(0.0, c["timeline_start"] - (eff_lead / c["speed"]))
            cmd.extend(["-ss", f"{a_src_start:.4f}", "-t", f"{a_src_dur:.4f}", "-i", c["path"]])
            clip_a_inputs.append((c, input_idx, a_tl_start, a_src_dur / c["speed"]))
            input_idx += 1

        vo_input: Optional[Tuple[int, Dict[str, Any]]] = None
        vo_raw = audio_tracks.get("voiceover")
        if vo_raw:
            vo_dict = {"path": vo_raw} if isinstance(vo_raw, (str, Path)) else dict(vo_raw)
            if vo_dict.get("path") and Path(vo_dict["path"]).is_file():
                cmd.extend(["-i", str(vo_dict["path"])])
                vo_input = (input_idx, vo_dict)
                input_idx += 1

        music_input: Optional[Tuple[int, Dict[str, Any]]] = None
        music_raw = audio_tracks.get("music")
        if music_raw:
            m_dict = {"path": music_raw} if isinstance(music_raw, (str, Path)) else dict(music_raw)
            if m_dict.get("path") and Path(m_dict["path"]).is_file():
                cmd.extend(["-stream_loop", "-1", "-i", str(m_dict["path"])])
                music_input = (input_idx, m_dict)
                input_idx += 1

        sfx_inputs: List[Tuple[int, Dict[str, Any]]] = []
        for s_idx, sfx in enumerate(audio_tracks.get("sfx") or []):
            sp: Optional[Path] = None
            if sfx.get("path") and Path(sfx["path"]).is_file():
                sp = Path(sfx["path"])
            elif sfx.get("preset"):
                sp = pa.resolve_sfx_path(str(sfx["preset"]), cache_root)
            if sp is not None:
                cmd.extend(["-i", str(sp)])
                sfx_inputs.append((input_idx, {**sfx, "_idx": s_idx}))
                input_idx += 1

        # ------------------------------------------------------------------
        # Build Plane 1 Video Filtergraph
        # ------------------------------------------------------------------
        clip_labels: List[str] = []
        light_leak_windows: List[Tuple[float, float]] = []

        for i, c in enumerate(clips):
            vin = clip_v_inputs[i]
            steps: List[str] = []
            if c["meta"]["hdr"]:
                steps.append("format=gbrpf32le,tonemap=hable:desat=0,colorspace=all=bt709:iall=bt2020:fast=1")
            if abs(c["speed"] - 1.0) > 1e-4:
                steps.append(f"setpts=(PTS-STARTPTS)/{c['speed']:.6f}")
            else:
                steps.append("setpts=PTS-STARTPTS")
            steps.append(f"fps={fps}")

            if c["fit"] == "contain":
                steps.append(
                    f"scale={width}:{height}:force_original_aspect_ratio=decrease:flags=lanczos,"
                    f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color=black,setsar=1"
                )
            else:
                steps.append(
                    f"scale={width}:{height}:force_original_aspect_ratio=increase:flags=lanczos,"
                    f"crop={width}:{height},setsar=1"
                )

            cam_f = _camera_filter_expr(
                c["camera"], width, height, c["out_duration"], seed=i + 1, use_coreimage=use_coreimage
            )
            if cam_f:
                steps.append(cam_f)

            # Per-clip color grading / LUT
            col = c["color"]
            eq_args = []
            if col.get("exposure") is not None:
                eq_args.append(f"brightness={mm.clamp(float(col['exposure']), -0.5, 0.5):.3f}")
            if col.get("contrast") is not None:
                eq_args.append(f"contrast={mm.clamp(float(col['contrast']), 0.5, 2.0):.3f}")
            if col.get("saturation") is not None:
                eq_args.append(f"saturation={mm.clamp(float(col['saturation']), 0.0, 2.5):.3f}")
            if eq_args:
                steps.append("eq=" + ":".join(eq_args))
            if col.get("lutPath") and Path(col["lutPath"]).is_file():
                safe_lut = str(Path(col["lutPath"]).resolve()).replace(":", r"\:").replace("'", r"\'")
                steps.append(f"lut3d=file='{safe_lut}'")

            # Smooth 3-step progressive rack-focus incoming/outgoing blur ramp
            if i > 0 and clips[i - 1]["transitionOut"]["preset"] == "rackFocus":
                td = clips[i - 1]["transitionOut"]["duration"]
                t_a = td * 0.30
                t_b = td * 0.62
                t_c = td * 0.92
                steps.append(f"gblur=sigma=11:steps=2:enable='between(t,0,{t_a:.3f})'")
                steps.append(f"gblur=sigma=6.5:steps=2:enable='between(t,{t_a:.3f},{t_b:.3f})'")
                steps.append(f"gblur=sigma=2.8:steps=2:enable='between(t,{t_b:.3f},{t_c:.3f})'")
            if i < len(clips) - 1 and c["transitionOut"]["preset"] == "rackFocus":
                td = c["transitionOut"]["duration"]
                t_end = c["out_duration"]
                t_s0 = max(0.0, t_end - td * 1.15)
                t_s1 = max(t_s0, t_end - td * 0.78)
                t_s2 = max(t_s1, t_end - td * 0.40)
                steps.append(f"gblur=sigma=2.8:steps=2:enable='between(t,{t_s0:.3f},{t_s1:.3f})'")
                steps.append(f"gblur=sigma=6.5:steps=2:enable='between(t,{t_s1:.3f},{t_s2:.3f})'")
                steps.append(f"gblur=sigma=11:steps=2:enable='gte(t,{t_s2:.3f})'")

            steps.append(f"trim=duration={c['out_duration']:.4f},setpts=PTS-STARTPTS,format=yuv420p")
            lbl = f"vc{i}"
            filter_parts.append(f"[{vin}:v]" + ",".join(steps) + f"[{lbl}]")
            clip_labels.append(lbl)

        # Combine clips with cuts / xfade transitions
        cur_v = clip_labels[0]
        running_dur = clips[0]["out_duration"]
        for i in range(len(clips) - 1):
            trans = clips[i]["transitionOut"]
            preset = trans["preset"]
            td = trans["duration"]
            nxt_v = clip_labels[i + 1]
            out_lbl = f"vjoin{i}"
            if preset == "cut" or td <= 0.01:
                filter_parts.append(f"[{cur_v}][{nxt_v}]concat=n=2:v=1:a=0[{out_lbl}]")
                running_dur += clips[i + 1]["out_duration"]
            else:
                offset = max(0.0, running_dur - td)
                xf_mode = (
                    "slideleft" if preset == "whipLeft"
                    else "slideright" if preset == "whipRight"
                    else "fade"
                )
                filter_parts.append(
                    f"[{cur_v}][{nxt_v}]xfade=transition={xf_mode}:duration={td:.4f}:offset={offset:.4f}[{out_lbl}]"
                )
                if preset == "lightLeak":
                    light_leak_windows.append((max(0.0, offset - td * 0.15), max(0.3, td)))
                running_dur = offset + clips[i + 1]["out_duration"]
            cur_v = out_lbl

        # Ensure exact frame rate & pad tail slightly so shortest=1 never drops last frame
        filter_parts.append(f"[{cur_v}]fps={fps},settb=1/{fps},tpad=stop_mode=clone:stop_duration=0.1,format=yuv420p[v_base_seq]")
        cur_v = "v_base_seq"

        # Overlay V2 B-roll cutaways & PiP clips
        for vi, vc in enumerate(v2_clips):
            vin = v2_inputs[vi]
            at = vc["at"]
            vdur = vc["duration"]
            vsteps = []
            if vc["meta"]["hdr"]:
                vsteps.append("format=gbrpf32le,tonemap=hable:desat=0,colorspace=all=bt709:iall=bt2020:fast=1")
            vsteps.append(f"fps={fps},trim=duration={vdur:.4f},setpts=PTS-STARTPTS+{at:.4f}/TB")

            if vc["mode"] == "pip":
                rect = vc["pipRect"]
                pw = _even(width * float(rect.get("w", 32)) / 100.0)
                ph = _even(height * float(rect.get("h", 28)) / 100.0)
                px = int(round(width * float(rect.get("x", 62)) / 100.0))
                py = int(round(height * float(rect.get("y", 14)) / 100.0))
                vsteps.append(
                    f"scale={pw}:{ph}:force_original_aspect_ratio=increase:flags=lanczos,"
                    f"crop={pw}:{ph},setsar=1,format=yuva420p"
                )
                filter_parts.append(f"[{vin}:v]" + ",".join(vsteps) + f"[v2p{vi}]")
                nxt = f"v_after_v2_{vi}"
                filter_parts.append(
                    f"[{cur_v}][v2p{vi}]overlay={px}:{py}:enable='between(t,{at:.4f},{at + vdur:.4f})':eof_action=pass:format=yuv420[{nxt}]"
                )
                cur_v = nxt
            else:
                vsteps.append(
                    f"scale={width}:{height}:force_original_aspect_ratio=increase:flags=lanczos,"
                    f"crop={width}:{height},setsar=1,format=yuv420p"
                )
                filter_parts.append(f"[{vin}:v]" + ",".join(vsteps) + f"[v2c{vi}]")
                nxt = f"v_after_v2_{vi}"
                filter_parts.append(
                    f"[{cur_v}][v2c{vi}]overlay=0:0:enable='between(t,{at:.4f},{at + vdur:.4f})':eof_action=pass:format=yuv420[{nxt}]"
                )
                cur_v = nxt

        # Warm optical light-leak screen transitions
        if leak_idx is not None and light_leak_windows:
            if len(light_leak_windows) > 1:
                splits = "".join(f"[lk_s{k}]" for k in range(len(light_leak_windows)))
                filter_parts.append(f"[{leak_idx}:v]format=yuv420p,split={len(light_leak_windows)}{splits}")
            for k, (lt0, ldur) in enumerate(light_leak_windows):
                src_lk = f"lk_s{k}" if len(light_leak_windows) > 1 else f"{leak_idx}:v"
                # Pad black before/after so blend timeline stays aligned with main video
                filter_parts.append(
                    f"[{src_lk}]fps={fps},settb=1/{fps},scale={width}:{height}:flags=bilinear,format=yuv420p,"
                    f"tpad=start_duration={lt0:.4f}:start_mode=add:color=black:"
                    f"stop_duration={max(0.1, total_dur - lt0):.4f}:stop_mode=add:color=black[lk_pad{k}]"
                )
                nxt = f"v_after_lk{k}"
                filter_parts.append(
                    f"[{cur_v}][lk_pad{k}]blend=all_mode=screen:all_opacity=0.72:shortest=1:"
                    f"enable='between(t,{lt0:.4f},{lt0 + ldur + 0.15:.4f})'[{nxt}]"
                )
                cur_v = nxt

        # Subject-plane dynamic rack-focus filters (smooth depth transitions across planes)
        scale_ref = min(width, height) / 1080.0
        subject_rf_filters = _build_subject_rack_focus_filters(plan, total_dur, scale_ref)

        # Optional 3-plane Behind-Subject Depth Pass (Vision Alpha Matte)
        if matte_idx is not None and behind_pipe_idx is not None and behind_band is not None:
            bx0, by0, bw, bh = behind_band
            filter_parts.append(f"[{cur_v}]split=2[v_d_bg][v_d_fg_src]")
            filter_parts.append(f"[{behind_pipe_idx}:v]format=yuva420p[v_d_ov]")
            filter_parts.append(f"[v_d_bg][v_d_ov]overlay={bx0}:{by0}:shortest=1:format=yuv420[v_d_mid]")
            filter_parts.append(
                f"[{matte_idx}:v]fps={fps},scale={width}:{height}:flags=bilinear:out_range=pc,format=gray,tpad=stop_mode=clone:stop_duration=0.1[v_d_matte]"
            )
            if subject_rf_filters:
                rf_chain = ",".join(subject_rf_filters)
                filter_parts.append(f"[v_d_fg_src]{rf_chain},format=rgba[v_d_fg_rgba]")
            else:
                filter_parts.append("[v_d_fg_src]format=rgba[v_d_fg_rgba]")
            filter_parts.append("[v_d_fg_rgba][v_d_matte]alphamerge,format=yuva420p[v_d_fg_cut]")
            filter_parts.append("[v_d_mid][v_d_fg_cut]overlay=0:0:shortest=1:format=yuv420[v_after_depth]")
            cur_v = "v_after_depth"
        elif subject_rf_filters:
            rf_chain = ",".join(subject_rf_filters)
            filter_parts.append(f"[{cur_v}]{rf_chain}[v_after_rf]")
            cur_v = "v_after_rf"

        # Animated Frosted Glass Pass (1/4-res blurred plane + animated 1-channel gray mask pipe!)
        if mask_pipe_idx is not None and glass_band is not None:
            gx0, gy0, gw, gh = glass_band
            qw = _even(max(64, width // 4))
            qh = _even(max(64, height // 4))
            filter_parts.append(f"[{cur_v}]split=2[v_g_main][v_g_blur_in]")
            filter_parts.append(
                f"[v_g_blur_in]scale={qw}:{qh}:flags=bilinear,"
                f"gblur=sigma=5.5:steps=2,"
                f"scale={width}:{height}:flags=bilinear,"
                f"crop={gw}:{gh}:{gx0}:{gy0},format=rgba[v_g_blurred]"
            )
            filter_parts.append(f"[{mask_pipe_idx}:v]format=gray[v_g_mask]")
            filter_parts.append("[v_g_blurred][v_g_mask]alphamerge,format=yuva420p[v_g_frosted]")
            filter_parts.append(
                f"[v_g_main][v_g_frosted]overlay={gx0}:{gy0}:shortest=1:format=yuv420[v_after_glass]"
            )
            cur_v = "v_after_glass"

        # Plane 3 Overlay Composite
        if overlay_pipe_idx is not None and front_band is not None:
            ox0, oy0, ow, oh = front_band
            filter_parts.append(f"[{overlay_pipe_idx}:v]format=yuva420p[v_ov_fmt]")
            filter_parts.append(
                f"[{cur_v}][v_ov_fmt]overlay={ox0}:{oy0}:shortest=1:format=yuv420[v_after_ov]"
            )
            cur_v = "v_after_ov"

        # Post-Composite Film Finish (unifies real footage + vector graphics optically!)
        if film_finish.get("lutPath") and Path(film_finish["lutPath"]).is_file():
            safe_lut = str(Path(film_finish["lutPath"]).resolve()).replace(":", r"\:").replace("'", r"\'")
            filter_parts.append(f"[{cur_v}]lut3d=file='{safe_lut}'[v_after_flut]")
            cur_v = "v_after_flut"

        halation_op = mm.clamp(float(film_finish.get("halationOpacity", 0.0)), 0.0, 0.5)
        if halation_op > 0.005:
            filter_parts.append(f"[{cur_v}]split=2[v_h_base][v_h_src]")
            filter_parts.append(
                "[v_h_src]eq=contrast=2.2:brightness=-0.18,gblur=sigma=10:steps=2,"
                "colorbalance=rh=0.32:gh=-0.12:bh=-0.22[v_h_glow]"
            )
            filter_parts.append(
                f"[v_h_base][v_h_glow]blend=all_mode=screen:all_opacity={halation_op:.3f}[v_after_hal]"
            )
            cur_v = "v_after_hal"

        if grain_idx is not None and grain_opacity > 0.005:
            g_op = mm.clamp(grain_opacity, 0.0, 0.45)
            filter_parts.append(f"[{grain_idx}:v]fps={fps},settb=1/{fps},format=yuv420p[v_grain_fmt]")
            filter_parts.append(
                f"[{cur_v}][v_grain_fmt]blend=all_mode=grainmerge:all_opacity={g_op:.3f}:shortest=1[v_after_grain]"
            )
            cur_v = "v_after_grain"

        vig_strength = mm.clamp(float(film_finish.get("vignetteStrength", 0.0)), 0.0, 1.0)
        if vig_strength > 0.005:
            # Angle scales gently from PI/6.5 (subtle) to PI/3.6 (strong)
            angle_rad = math.pi / (6.8 - 3.0 * vig_strength)
            filter_parts.append(f"[{cur_v}]vignette=angle={angle_rad:.4f}[v_after_vig]")
            cur_v = "v_after_vig"

        filter_parts.append(
            f"[{cur_v}]format=yuv420p,setparams=color_primaries=bt709:color_trc=bt709:colorspace=bt709:range=tv[vout]"
        )

        # ------------------------------------------------------------------
        # Build Plane 2 Audio Bus Filtergraph
        # ------------------------------------------------------------------
        has_any_audio = bool(clip_a_inputs or vo_input or music_input or sfx_inputs)
        if has_any_audio:
            # Exact-duration silence anchor guarantees synced audio length
            filter_parts.append(
                f"anullsrc=r=48000:cl=stereo,atrim=duration={total_dur:.4f},asetpts=PTS-STARTPTS[a_anchor]"
            )
            voice_streams: List[str] = []

            # A-roll clip audio segments (with J/L cuts + 15ms click-free fade / acrossfade)
            contiguous_no_jl = (
                len(clip_a_inputs) == len(clips)
                and len(clips) > 1
                and all(
                    c["audioLeadMs"] == 0.0
                    and c["audioLagMs"] == 0.0
                    and c["transitionOut"]["preset"] == "cut"
                    for c in clips
                )
            )
            if contiguous_no_jl:
                prev_a = None
                for ci, (c, a_idx, _tl_s, seg_dur) in enumerate(clip_a_inputs):
                    asteps = ["aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo"]
                    atempo = _atempo_chain(c["speed"])
                    if atempo:
                        asteps.append(atempo)
                    if abs(c["audioGain"]) > 0.05:
                        asteps.append(f"volume={c['audioGain']:.2f}dB")
                    asteps.append(f"atrim=duration={seg_dur:.4f},asetpts=PTS-STARTPTS")
                    albl = f"ac_{ci}"
                    filter_parts.append(f"[{a_idx}:a]" + ",".join(asteps) + f"[{albl}]")
                    if prev_a is None:
                        prev_a = albl
                    else:
                        xf_a = f"axf_{ci}"
                        filter_parts.append(f"[{prev_a}][{albl}]acrossfade=d=0.015:c1=tri:c2=tri[{xf_a}]")
                        prev_a = xf_a
                if prev_a:
                    voice_streams.append(prev_a)
            else:
                for ci, (c, a_idx, tl_start, seg_dur) in enumerate(clip_a_inputs):
                    asteps = ["aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo"]
                    atempo = _atempo_chain(c["speed"])
                    if atempo:
                        asteps.append(atempo)
                    if abs(c["audioGain"]) > 0.05:
                        asteps.append(f"volume={c['audioGain']:.2f}dB")
                    fade_out_start = max(0.0, seg_dur - 0.015)
                    asteps.append(
                        f"atrim=duration={seg_dur:.4f},asetpts=PTS-STARTPTS,"
                        f"afade=t=in:st=0:d=0.015,afade=t=out:st={fade_out_start:.4f}:d=0.015"
                    )
                    delay_ms = int(round(tl_start * 1000.0))
                    if delay_ms > 0:
                        asteps.append(f"adelay={delay_ms}|{delay_ms}")
                    albl = f"ac_{ci}"
                    filter_parts.append(f"[{a_idx}:a]" + ",".join(asteps) + f"[{albl}]")
                    voice_streams.append(albl)

            # Independent Voiceover track
            if vo_input is not None:
                v_idx, vo_d = vo_input
                vo_start_ms = int(round(max(0.0, float(vo_d.get("start", 0.0))) * 1000.0))
                vo_db = float(vo_d.get("volumeDb", 0.0))
                vsteps = [
                    "aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo",
                    f"volume={vo_db:.2f}dB",
                ]
                if vo_start_ms > 0:
                    vsteps.append(f"adelay={vo_start_ms}|{vo_start_ms}")
                filter_parts.append(f"[{v_idx}:a]" + ",".join(vsteps) + "[a_vo]")
                voice_streams.append("a_vo")

            # Build Voice Bus (only split sidechain key when Music Bed is present!)
            mix_inputs: List[str] = ["a_anchor"]
            has_voice = len(voice_streams) > 0
            if has_voice:
                need_sc = music_input is not None
                if len(voice_streams) == 1:
                    if need_sc:
                        filter_parts.append(f"[{voice_streams[0]}]asplit=2[a_vox][a_sc]")
                        mix_inputs.append("a_vox")
                    else:
                        mix_inputs.append(voice_streams[0])
                else:
                    v_in = "".join(f"[{s}]" for s in voice_streams)
                    if need_sc:
                        filter_parts.append(
                            f"{v_in}amix=inputs={len(voice_streams)}:duration=longest:normalize=0:dropout_transition=0,"
                            f"asplit=2[a_vox][a_sc]"
                        )
                    else:
                        filter_parts.append(
                            f"{v_in}amix=inputs={len(voice_streams)}:duration=longest:normalize=0:dropout_transition=0[a_vox]"
                        )
                    mix_inputs.append("a_vox")

            # Music Bed with smooth sidechaincompress ducking under speech
            if music_input is not None:
                m_idx, m_d = music_input
                m_vol_db = float(m_d.get("volumeDb", -14.0))
                fade_in = max(0.0, float(m_d.get("fadeIn", 0.35)))
                fade_out = max(0.0, float(m_d.get("fadeOut", 0.6)))
                fo_st = max(0.0, total_dur - fade_out)
                msteps = [
                    "aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo",
                    f"atrim=duration={total_dur:.4f},asetpts=PTS-STARTPTS",
                    f"volume={m_vol_db:.2f}dB",
                ]
                if fade_in > 0.01:
                    msteps.append(f"afade=t=in:st=0:d={fade_in:.3f}")
                if fade_out > 0.01:
                    msteps.append(f"afade=t=out:st={fo_st:.3f}:d={fade_out:.3f}")
                filter_parts.append(f"[{m_idx}:a]" + ",".join(msteps) + "[a_bed]")
                if has_voice:
                    # Smooth human-paced sidechain ducking under voice
                    filter_parts.append(
                        "[a_bed][a_sc]sidechaincompress=threshold=0.025:ratio=6:attack=20:release=420:makeup=1[a_music_ducked]"
                    )
                    mix_inputs.append("a_music_ducked")
                else:
                    mix_inputs.append("a_bed")

            # Timed SFX with restrained headroom (-18..-24 dBFS, auto capped <= -17 dBFS) & deterministic +/-4% pitch jitter
            for si, (s_idx, s_d) in enumerate(sfx_inputs):
                at_ms = int(round(max(0.0, float(s_d.get("at", 0.0))) * 1000.0))
                max_db = -17.0 if s_d.get("auto") else -12.0
                s_db = mm.clamp(float(s_d.get("volumeDb", -20.0)), -36.0, max_db)
                if s_d.get("pitchRatio") is not None:
                    pitch_ratio = mm.clamp(float(s_d["pitchRatio"]), 0.96, 1.04)
                else:
                    jitter_max = float(s_d.get("pitchJitter", 0.04))
                    # Deterministic variance across [-jitter_max, +jitter_max]
                    h_seed = ((si * 2654435761) & 0xFFFF) / 65535.0
                    pitch_ratio = 1.0 + (2.0 * h_seed - 1.0) * jitter_max
                ssteps = [
                    "aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo",
                    f"asetrate={48000.0 * pitch_ratio:.2f},aresample=48000",
                    f"volume={s_db:.2f}dB",
                ]
                if at_ms > 0:
                    ssteps.append(f"adelay={at_ms}|{at_ms}")
                slbl = f"a_sfx_{si}"
                filter_parts.append(f"[{s_idx}:a]" + ",".join(ssteps) + f"[{slbl}]")
                mix_inputs.append(slbl)

            # Master mix + EBU R128 -14 LUFS loudnorm
            m_in_str = "".join(f"[{s}]" for s in mix_inputs)
            filter_parts.append(
                f"{m_in_str}amix=inputs={len(mix_inputs)}:duration=first:normalize=0:dropout_transition=0,"
                f"atrim=duration={total_dur:.4f},loudnorm=I=-14:TP=-1.5:LRA=11[aout]"
            )

        filter_script = job_dir / "filter_complex.txt"
        filter_script.write_text(";\n".join(filter_parts), encoding="utf-8")

        # Video encoder configuration (VideoToolbox H.264 / HEVC)
        is_4k = (width * height) > 2_500_000
        bitrate = "52M" if is_4k else "18M"
        if codec.lower() in ("hevc", "h265"):
            v_enc = [
                "-c:v", "hevc_videotoolbox",
                "-tag:v", "hvc1",
                "-b:v", "38M" if is_4k else "14M",
            ]
            actual_codec = "hevc_videotoolbox"
        else:
            v_enc = [
                "-c:v", "h264_videotoolbox",
                "-profile:v", "high",
                "-b:v", bitrate,
            ]
            actual_codec = "h264_videotoolbox"

        cmd.extend([
            "-filter_complex_script", str(filter_script),
            "-map", "[vout]",
            *(["-map", "[aout]", "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2"] if has_any_audio else ["-an"]),
            "-frames:v", str(total_frames),
            "-r", str(fps),
            *v_enc,
            "-pix_fmt", "yuv420p",
            "-color_primaries", "bt709",
            "-color_trc", "bt709",
            "-colorspace", "bt709",
            "-movflags", "+faststart",
            str(out_path),
        ])

        ffmpeg_log = job_dir / "ffmpeg.log"
        t_render_start = time.monotonic()
        emit("render", 15.0, total_frames=total_frames)

        overlay_cache: Dict[Any, bytes] = {}
        mask_cache: Dict[Any, bytes] = {}
        behind_cache: Dict[Any, bytes] = {}
        stats = {"steady_hits": 0, "steady_misses": 0}

        with ffmpeg_log.open("wb") as log_f:
            proc = subprocess.Popen(
                cmd,
                stdin=subprocess.PIPE if overlay_pipe_idx is not None else subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=log_f,
                pass_fds=tuple(pass_fds),
            )
            # Parent closes read ends immediately after spawn so child owns them
            for rfd in pass_fds:
                try:
                    os.close(rfd)
                except OSError:
                    pass
            for wt, _ in pipe_writers:
                wt.start()

            try:
                for f_idx in range(total_frames):
                    t_cur = f_idx / float(fps)
                    focus_state = _eval_focus_state(plan, t_cur)

                    if behind_band is not None and behind_q is not None:
                        b_raw, _ = _composite_overlay_frame(
                            behind_prepared,
                            t_cur,
                            width,
                            height,
                            fps,
                            behind_band,
                            None,
                            behind_cache,
                            {},
                            stats,
                            focus_state=focus_state,
                        )
                        behind_q.put(b_raw)

                    if front_band is not None:
                        ov_raw, mk_raw = _composite_overlay_frame(
                            front_prepared,
                            t_cur,
                            width,
                            height,
                            fps,
                            front_band,
                            glass_band,
                            overlay_cache,
                            mask_cache,
                            stats,
                            focus_state=focus_state,
                        )
                        if mask_q is not None and mk_raw is not None:
                            mask_q.put(mk_raw)
                        assert proc.stdin is not None
                        try:
                            proc.stdin.write(ov_raw)
                        except BrokenPipeError:
                            break

                    if f_idx % max(1, fps // 2) == 0 or f_idx == total_frames - 1:
                        pct = 15.0 + 80.0 * ((f_idx + 1) / total_frames)
                        emit("render", pct, rendered_frames=f_idx + 1, total_frames=total_frames)

                if proc.stdin is not None:
                    try:
                        proc.stdin.close()
                    except OSError:
                        pass
                for _, wq in pipe_writers:
                    wq.put(None)
                for wt, _ in pipe_writers:
                    wt.join(timeout=30)
                rc = proc.wait(timeout=300)
            except BaseException:
                for _, wq in pipe_writers:
                    wq.put(None)
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait()
                for wt, _ in pipe_writers:
                    wt.join(timeout=5)
                raise

        if pipe_errors:
            raise RuntimeError(f"Pipe writer error: {pipe_errors[0]}")

        if rc != 0 or not out_path.is_file() or out_path.stat().st_size == 0:
            err_tail = ffmpeg_log.read_text(encoding="utf-8", errors="replace")[-2200:]
            # Automatic clean fallback if CoreImage failed on unusual host/display
            if use_coreimage and "coreimage" in err_tail.lower():
                return render_work(
                    work_spec,
                    out_mp4,
                    width=width,
                    height=height,
                    fps=fps,
                    data_dir=data_dir,
                    font_css=font_css,
                    vision_matte_fn=vision_matte_fn,
                    progress_cb=progress_cb,
                    codec=codec,
                    use_coreimage=False,
                )
            raise RuntimeError(f"FFmpeg hybrid render failed (exit {rc}):\n{err_tail}")

        t_render = time.monotonic() - t_render_start
        t_total = time.monotonic() - t_total_start
        emit("done", 100.0, rendered_frames=total_frames, total_frames=total_frames)

        return {
            "output_path": str(out_path),
            "width": width,
            "height": height,
            "fps": fps,
            "duration": round(total_dur, 4),
            "frames": total_frames,
            "elapsed_sec": round(t_total, 3),
            "timings": {
                "probe_sec": round(t_probe, 3),
                "bake_sec": round(t_bake, 3),
                "render_sec": round(t_render, 3),
            },
            "steady_cache_hits": stats["steady_hits"],
            "steady_cache_misses": stats["steady_misses"],
            "sprite_count": len(baked_map),
            "glass_enabled": glass_band is not None,
            "depth_enabled": depth_matte_path is not None,
            "rack_focus_enabled": bool(plan.get("rack_focus_cues") or plan.get("focus_plane") is not None),
            "head_box": detected_head_box,
            "auto_velocity_sfx_count": len(plan.get("auto_velocity_sfx") or []),
            "auto_velocity_sfx": list(plan.get("auto_velocity_sfx") or []),
            "audio_enabled": has_any_audio,
            "codec": actual_codec,
            "light_sample": light_sample,
        }
    finally:
        job_tmp.cleanup()
        if temp_cache_handle is not None:
            temp_cache_handle.cleanup()


# ---------------------------------------------------------------------------
# < 2-Second Visual Preflight Contact Sheet
# ---------------------------------------------------------------------------
def _select_preflight_timestamps(plan: Dict[str, Any]) -> List[Tuple[float, str]]:
    """Auto-select 4-6 high-signal timestamps: hook, caption, card, transition, end."""
    dur = plan["total_duration"]
    picks: List[Tuple[float, str]] = []

    def add_unique(t: float, label: str) -> None:
        tc = round(mm.clamp(t, 0.05, max(0.05, dur - 0.05)), 2)
        if all(abs(tc - existing[0]) >= 0.25 for existing in picks):
            picks.append((tc, label))

    # 1. Hook frame
    add_unique(min(0.35, dur * 0.12), "Hook")

    # 2. First caption mid-word peak
    for ov in plan["overlays"]:
        if ov.get("type") == "caption_phrase":
            words = ov.get("words") or []
            if words:
                mid_w = words[len(words) // 2]
                add_unique((float(mid_w["start"]) + float(mid_w["end"])) * 0.5, "Caption")
            else:
                add_unique((ov["start"] + ov["end"]) * 0.5, "Caption")
            break

    # 3. Structured cards (up to 2 distinct cards at settled mid-hold)
    card_count = 0
    for ov in plan["overlays"]:
        if ov.get("type") in CARD_LAYER_TYPES:
            mid = ov["start"] + min((ov["end"] - ov["start"]) * 0.5, max(0.35, (ov["end"] - ov["start"]) * 0.45))
            add_unique(mid, str(ov.get("type")))
            card_count += 1
            if card_count >= 2:
                break

    # 4. First multi-clip transition midpoint or rack-focus depth pull midpoint
    clips = plan["clips"]
    for i in range(len(clips) - 1):
        tr = clips[i]["transitionOut"]
        if tr["preset"] != "cut":
            cut_t = clips[i]["timeline_end"] - tr["duration"] * 0.5
            add_unique(cut_t, f"Trans:{tr['preset']}")
            break
    for cue in plan.get("rack_focus_cues") or []:
        if len(picks) < 5:
            add_unique((cue["start"] + cue["end"]) * 0.5, "RackFocus")
            break
    if len(clips) > 1 and len(picks) < 5:
        add_unique(clips[1]["timeline_start"] + min(0.4, clips[1]["out_duration"] * 0.35), "Clip 2")

    # 5. End / CTA frame
    add_unique(max(0.1, dur - min(0.35, dur * 0.12)), "End")

    # Fill to at least 4 frames evenly if work is minimal
    if len(picks) < 4:
        for frac in (0.15, 0.40, 0.68, 0.90):
            add_unique(dur * frac, f"{int(frac * 100)}%")
            if len(picks) >= 4:
                break

    picks.sort(key=lambda x: x[0])
    return picks[:6]


def _extract_bg_frame_at(
    plan: Dict[str, Any],
    t: float,
    tile_w: int,
    tile_h: int,
) -> Image.Image:
    """Fast single-frame FFmpeg extract for preflight tile background (<50ms)."""
    clips = plan["clips"]
    # Check V2 cutaway override first
    target_path = clips[0]["path"]
    target_src_t = clips[0]["start"]
    target_hdr = clips[0]["meta"]["hdr"]
    target_fit = clips[0]["fit"]

    for c in clips:
        if c["timeline_start"] <= t <= c["timeline_end"] + 0.01:
            local = max(0.0, t - c["timeline_start"]) * c["speed"]
            target_path = c["path"]
            target_src_t = min(c["end"] - 0.02, c["start"] + local)
            target_hdr = c["meta"]["hdr"]
            target_fit = c["fit"]
            break

    for vc in plan["v2_clips"]:
        if vc["mode"] == "cutaway" and vc["at"] <= t <= vc["at"] + vc["duration"]:
            target_path = vc["path"]
            target_src_t = vc["start"] + (t - vc["at"])
            target_hdr = vc["meta"]["hdr"]
            target_fit = "cover"
            break

    vf_parts = []
    if target_hdr:
        vf_parts.append("format=gbrpf32le,tonemap=hable:desat=0,colorspace=all=bt709:iall=bt2020:fast=1")
    if target_fit == "contain":
        vf_parts.append(
            f"scale={tile_w}:{tile_h}:force_original_aspect_ratio=decrease:flags=bilinear,"
            f"pad={tile_w}:{tile_h}:(ow-iw)/2:(oh-ih)/2:color=black"
        )
    else:
        vf_parts.append(
            f"scale={tile_w}:{tile_h}:force_original_aspect_ratio=increase:flags=bilinear,"
            f"crop={tile_w}:{tile_h}"
        )

    cmd = [
        "ffmpeg", "-nostdin", "-v", "error",
        "-ss", f"{max(0.0, target_src_t):.3f}",
        "-i", str(target_path),
        "-frames:v", "1",
        "-vf", ",".join(vf_parts),
        "-f", "rawvideo",
        "-pix_fmt", "rgb24",
        "pipe:1",
    ]
    res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=15)
    expected = tile_w * tile_h * 3
    if res.returncode == 0 and len(res.stdout) >= expected:
        return Image.frombytes("RGB", (tile_w, tile_h), res.stdout[:expected]).convert("RGBA")
    return Image.new("RGBA", (tile_w, tile_h), (24, 24, 26, 255))


def render_preflight_sheet(
    work_spec: Dict[str, Any],
    out_png: os.PathLike | str,
    timestamps: Optional[List[float]] = None,
    width: int = 1080,
    height: int = 1920,
    data_dir: Optional[os.PathLike | str] = None,
    font_css: Optional[str] = None,
    fps: int = 30,
) -> Dict[str, Any]:
    """Render 4-6 key frames into a labeled PNG contact sheet in < 2-3 seconds.

    Uses the exact same Sprite Baker (`sprite_baker.cjs`), optical light sampler,
    analytical motion transforms, and frosted glass blur as `render_work()`, while
    extracting single frames directly at tile resolution for ultra-fast preflight.
    """
    t0 = time.monotonic()
    width = _even(width)
    height = _even(height)
    out_path = Path(out_png).expanduser().resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)

    cache_root, temp_cache_handle = _resolve_cache_root(data_dir)
    job_tmp = tempfile.TemporaryDirectory(prefix="sadeq-preflight-", dir=str(cache_root))
    job_dir = Path(job_tmp.name)

    try:
        plan = _normalize_work_spec(work_spec, width, height, fps)
        if timestamps is not None and len(timestamps) > 0:
            picks = [(mm.clamp(float(ts), 0.0, max(0.0, plan["total_duration"] - 0.01)), f"Frame {i + 1}") for i, ts in enumerate(timestamps[:6])]
        else:
            picks = _select_preflight_timestamps(plan)

        # Render tiles at 1/3 scale (e.g. 360x640 for 1080x1920) for razor-sharp <2s sheet
        tile_scale = min(1.0, 360.0 / min(width, height))
        tile_w = _even(width * tile_scale)
        tile_h = _even(height * tile_scale)
        sx = tile_w / float(width)
        sy = tile_h / float(height)

        # Filter overlays to ONLY those visible at one of the sampled timestamps!
        needed_overlays = [
            ov for ov in plan["overlays"]
            if any(ov["start"] <= ts < ov["end"] for ts, _ in picks)
        ]

        # Run footage light sampling + background tile seeks (+ optional head-box lookup) in parallel!
        resolved_font_css = _collect_font_css(plan, font_css)
        need_preflight_head = any(
            ov.get("type") == "depthTitle"
            and ov.get("zPlane") == "behind_subject"
            and not ov.get("headBox")
            and ov.get("headGap") is not False
            for ov in needed_overlays
        )

        with concurrent.futures.ThreadPoolExecutor(max_workers=min(6, len(picks) + 2)) as pool:
            bg_futures = [pool.submit(_extract_bg_frame_at, plan, ts, tile_w, tile_h) for ts, _ in picks]
            light_future = (
                pool.submit(
                    sample_footage_light,
                    plan["clips"][0]["path"],
                    plan["clips"][0]["start"] + min(0.5, plan["clips"][0]["src_duration"] * 0.35),
                )
                if plan["film_finish"].get("matchWhiteBalance", True) and plan["clips"]
                else None
            )
            head_future = None
            if (
                need_preflight_head
                and plan["clips"]
                and _vision_cutout is not None
                and hasattr(_vision_cutout, "detect_head_box")
                and _vision_cutout.is_available()
            ):
                c0 = plan["clips"][0]
                head_future = pool.submit(
                    _vision_cutout.detect_head_box,
                    c0["path"],
                    c0["start"],
                    c0["end"],
                    cache_root,
                )

            light_sample = light_future.result() if light_future else None
            if head_future is not None:
                try:
                    pf_head_box = head_future.result()
                except Exception:
                    pf_head_box = None
                if isinstance(pf_head_box, dict):
                    for ov in needed_overlays:
                        if (
                            ov.get("type") == "depthTitle"
                            and ov.get("zPlane") == "behind_subject"
                            and not ov.get("headBox")
                            and ov.get("headGap") is not False
                        ):
                            ov["headBox"] = pf_head_box

            # Bake needed sprites at tile resolution directly for 3x faster PNG capture!
            baked_map = _bake_sprites(
                needed_overlays,
                width=tile_w,
                height=tile_h,
                font_css=resolved_font_css,
                light_sample=light_sample,
                work_dir=job_dir,
                dpr=1,
            )
            bg_tiles = [f.result() for f in bg_futures]

        prepared: List[Dict[str, Any]] = []
        for ov in needed_overlays:
            bm = baked_map.get(ov["id"])
            if not bm:
                continue
            prepared.append(
                {
                    "layer": ov,
                    "base_img": Image.open(bm["path"]).convert("RGBA"),
                    "state_imgs": [Image.open(sp).convert("RGBA") for sp in bm["states"]] if bm.get("states") else None,
                    "mask_img": Image.open(bm["maskPath"]).convert("L") if bm.get("maskPath") else None,
                    "anchor": (float(bm["anchorX"]), float(bm["anchorY"])),
                }
            )

        rendered_tiles: List[Tuple[Image.Image, str]] = []
        ov_cache: Dict[Any, bytes] = {}
        mk_cache: Dict[Any, bytes] = {}
        dummy_stats = {"steady_hits": 0, "steady_misses": 0}
        full_band = (0, 0, tile_w, tile_h)
        has_glass = any(p["mask_img"] is not None for p in prepared)

        for idx, ((ts, label), bg_tile) in enumerate(zip(picks, bg_tiles)):
            tile = bg_tile.copy()
            focus_state = _eval_focus_state(plan, ts)
            subj_blur = _clip_rack_focus_blur_at(plan, ts)
            if focus_state is not None:
                f_pos, f_max_sig, _ = focus_state
                subj_blur = max(subj_blur, mm.depth_blur_sigma("subject", f_pos, max_sigma=f_max_sig))
            if subj_blur > 0.25:
                tile = tile.filter(ImageFilter.GaussianBlur(radius=max(0.6, subj_blur * sx)))

            ov_bytes, mk_bytes = _composite_overlay_frame(
                prepared,
                ts,
                tile_w,
                tile_h,
                fps,
                full_band,
                full_band if has_glass else None,
                ov_cache,
                mk_cache,
                dummy_stats,
                focus_state=focus_state,
            )
            # Apply true frosted glass blur on tile matching Plane 1 1/4-res blur
            if has_glass and mk_bytes is not None:
                mask_im = Image.frombytes("L", (tile_w, tile_h), mk_bytes)
                if mask_im.getbbox() is not None:
                    blur_bg = tile.filter(ImageFilter.GaussianBlur(radius=max(3.0, 14.0 * sx)))
                    tile = Image.composite(blur_bg, tile, mask_im)

            ov_im = Image.frombytes("RGBA", (tile_w, tile_h), ov_bytes)
            tile.alpha_composite(ov_im, (0, 0))
            rendered_tiles.append((tile.convert("RGB"), f"t={ts:.2f}s · {label}"))

        # Compose clean labeled contact sheet grid
        n_tiles = len(rendered_tiles)
        cols = min(3, n_tiles) if n_tiles >= 4 else max(1, n_tiles)
        rows = math.ceil(n_tiles / cols)
        pad = 20
        header_h = 44
        label_h = 34
        sheet_w = cols * tile_w + (cols + 1) * pad
        sheet_h = header_h + rows * (tile_h + label_h) + (rows + 1) * pad

        sheet = Image.new("RGB", (sheet_w, sheet_h), (16, 16, 18))
        draw = ImageDraw.Draw(sheet)
        try:
            font = ImageFont.truetype("/System/Library/Fonts/Helvetica.ttc", 18)
            hdr_font = ImageFont.truetype("/System/Library/Fonts/Helvetica.ttc", 20)
        except Exception:
            font = ImageFont.load_default()
            hdr_font = font

        hdr_text = f"Sadeq Studio Preflight  |  {width}x{height} @{fps}fps  |  {plan['total_duration']:.2f}s  |  {n_tiles} frames"
        draw.text((pad, 12), hdr_text, fill=(238, 234, 226), font=hdr_font)

        for idx, (tile_img, lbl) in enumerate(rendered_tiles):
            r = idx // cols
            c = idx % cols
            tx = pad + c * (tile_w + pad)
            ty = header_h + pad + r * (tile_h + label_h + pad)
            sheet.paste(tile_img, (tx, ty))
            draw.rectangle((tx, ty, tx + tile_w - 1, ty + tile_h - 1), outline=(64, 64, 70), width=1)
            # Subtle chest safe-zone ticks (y=56%..70%) on tile outer border
            sz_top = ty + int(round(tile_h * 0.56))
            sz_bot = ty + int(round(tile_h * 0.70))
            draw.line((tx, sz_top, tx + 8, sz_top), fill=(226, 168, 87), width=2)
            draw.line((tx, sz_bot, tx + 8, sz_bot), fill=(226, 168, 87), width=2)
            draw.text((tx + 6, ty + tile_h + 7), lbl, fill=(214, 210, 202), font=font)

        sheet.save(out_path, format="PNG", optimize=False)
        elapsed = time.monotonic() - t0
        return {
            "output_path": str(out_path),
            "width": sheet_w,
            "height": sheet_h,
            "tile_size": (tile_w, tile_h),
            "timestamps": [ts for ts, _ in picks],
            "labels": [lbl for _, lbl in picks],
            "tile_count": n_tiles,
            "sprite_count": len(baked_map),
            "elapsed_sec": round(elapsed, 3),
        }
    finally:
        job_tmp.cleanup()
        if temp_cache_handle is not None:
            temp_cache_handle.cleanup()
