"""Deterministic procedural finishing asset generator & local cache for Sadeq Studio.

Generates and caches reusable finishing assets strictly under
`<data_dir>/.render-cache/assets/` (never inside the repository root):
  - Clumped organic 35mm film grain loop plate (half-res noise upscaled 2x bicubic)
  - Warm optical amber/gold light-leak flash clip (`screen`-blend ready)
  - Restrained 48 kHz stereo WAV SFX kit (zero external copyrighted audio)
"""
from __future__ import annotations

import array
import hashlib
import math
import os
import random
import re
import subprocess
import uuid
import wave
from pathlib import Path
from typing import Dict, Optional, Tuple

from PIL import Image, ImageDraw, ImageFilter

try:
    import numpy as np  # type: ignore
except ImportError:
    np = None  # type: ignore


ASSET_RECIPE_VERSION = "v1"
SFX_SAMPLE_RATE = 48000
SFX_NAMES = (
    "whoosh_soft",
    "tick_muted",
    "pop_subtle",
    "riser_soft",
    "thump_soft",
)
SFX_ALIASES = {
    "whoosh": "whoosh_soft",
    "whoosh_soft": "whoosh_soft",
    "air_whoosh": "whoosh_soft",
    "tick": "tick_muted",
    "tick_muted": "tick_muted",
    "ui_tick": "tick_muted",
    "click": "tick_muted",
    "pop": "pop_subtle",
    "pop_subtle": "pop_subtle",
    "soft_pop": "pop_subtle",
    "riser": "riser_soft",
    "riser_soft": "riser_soft",
    "riser_subtle": "riser_soft",
    "thump": "thump_soft",
    "thump_soft": "thump_soft",
    "sub_thump": "thump_soft",
}

# Map canonical Sadeq Studio SFX cues to cached ElevenLabs studio-v3 Foley WAVs
STUDIO_V3_CANONICAL_MAP = {
    "whoosh_soft": ("whoosh_silk_fast", "whoosh_velvet_wide"),
    "thump_soft": ("sub_impact_warm", "cinematic_resolve_boom"),
    "pop_subtle": ("ui_pop_glass", "ui_drop_confirm"),
    "tick_muted": ("tick_precision_soft", "ui_click_soft"),
    "riser_soft": ("riser_airy_crystalline", "shimmer_emerald_reveal"),
}
_PROJECT_ID_RE = re.compile(r"^[a-f0-9]{12}$")


def _studio_v3_dir(data_dir: os.PathLike | str) -> Optional[Path]:
    """Return `<data_dir>/sfx-library/studio-v3` if cached on disk (supports `<data_dir>/<pid>` too)."""
    base = Path(data_dir).expanduser().resolve()
    direct = base / "sfx-library" / "studio-v3"
    if direct.is_dir():
        return direct
    if _PROJECT_ID_RE.fullmatch(base.name):
        parent_lib = base.parent / "sfx-library" / "studio-v3"
        if parent_lib.is_dir():
            return parent_lib
    return None


def _wyzowl_kit_dir(data_dir: os.PathLike | str) -> Optional[Path]:
    """Return `<data_dir>/sfx-library/wyzowl-sfx-kit` if installed on disk."""
    base = Path(data_dir).expanduser().resolve()
    direct = base / "sfx-library" / "wyzowl-sfx-kit"
    if direct.is_dir():
        return direct
    if _PROJECT_ID_RE.fullmatch(base.name):
        parent_lib = base.parent / "sfx-library" / "wyzowl-sfx-kit"
        if parent_lib.is_dir():
            return parent_lib
    return None


def _resolve_wyzowl_wav(raw_preset: str, data_dir: os.PathLike | str) -> Optional[Path]:
    """Resolve `wyzowl:<id>` or a bare Wyzowl CC0 sound ID to its 48kHz/24-bit WAV path."""
    kit_dir = _wyzowl_kit_dir(data_dir)
    if kit_dir is None:
        return None
    sounds_json = kit_dir / "sounds.json"
    if not sounds_json.is_file():
        return None
    token = str(raw_preset).strip()
    if token.lower().startswith("wyzowl:"):
        token = token.split(":", 1)[1].strip()
    token = token.removesuffix(".wav")
    alt = token.lower().replace("_", "-")
    try:
        import json as _json
        data = _json.loads(sounds_json.read_text(encoding="utf-8"))
        for item in data.get("sounds") or []:
            if not isinstance(item, dict):
                continue
            sid = str(item.get("id") or "").strip()
            if sid == token or sid.lower() == alt:
                rel = str(item.get("file") or "").strip()
                if rel:
                    cand = (kit_dir / rel).resolve()
                    if cand.is_file() and cand.stat().st_size >= 44:
                        return cand
    except Exception:
        return None
    return None


def _resolve_studio_v3_wav(name_or_canonical: str, data_dir: os.PathLike | str) -> Optional[Path]:
    """Return a cached ElevenLabs studio-v3 WAV matching `name_or_canonical`, if present."""
    lib_dir = _studio_v3_dir(data_dir)
    if lib_dir is None:
        return None

    direct_wav = lib_dir / f"{name_or_canonical}.wav"
    if direct_wav.is_file() and direct_wav.stat().st_size >= 44:
        return direct_wav

    for cue_id in STUDIO_V3_CANONICAL_MAP.get(name_or_canonical, ()):
        cand = lib_dir / f"{cue_id}.wav"
        if cand.is_file() and cand.stat().st_size >= 44:
            return cand
    return None


def _assets_root(data_dir: os.PathLike | str) -> Path:
    root = Path(data_dir).expanduser().resolve() / ".render-cache" / "assets"
    root.mkdir(parents=True, exist_ok=True)
    return root


def _even(n: int) -> int:
    return max(2, int(round(n)) // 2 * 2)


def _run_ffmpeg_with_vt_fallback(
    base_args: list[str],
    output_path: Path,
    bitrate: str = "18M",
    stdin_bytes: Optional[bytes] = None,
    timeout: int = 120,
) -> None:
    """Encode via h264_videotoolbox on Apple Silicon with automatic libx264 fallback."""
    vt_cmd = [
        *base_args,
        "-c:v", "h264_videotoolbox",
        "-profile:v", "high",
        "-b:v", bitrate,
        "-pix_fmt", "yuv420p",
        "-color_primaries", "bt709",
        "-color_trc", "bt709",
        "-colorspace", "bt709",
        "-movflags", "+faststart",
        "-y", str(output_path),
    ]
    res = subprocess.run(
        vt_cmd,
        input=stdin_bytes,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        timeout=timeout,
    )
    if res.returncode == 0 and output_path.is_file() and output_path.stat().st_size > 0:
        return

    sw_cmd = [
        *base_args,
        "-c:v", "libx264",
        "-preset", "fast",
        "-crf", "16",
        "-pix_fmt", "yuv420p",
        "-color_primaries", "bt709",
        "-color_trc", "bt709",
        "-colorspace", "bt709",
        "-movflags", "+faststart",
        "-y", str(output_path),
    ]
    res2 = subprocess.run(
        sw_cmd,
        input=stdin_bytes,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        timeout=timeout,
    )
    if res2.returncode != 0 or not output_path.is_file() or output_path.stat().st_size == 0:
        err = (res2.stderr or res.stderr or b"").decode("utf-8", errors="replace")[-1200:]
        raise RuntimeError(f"FFmpeg asset generation failed: {err}")


def ensure_grain_plate(
    data_dir: os.PathLike | str,
    width: int = 1080,
    height: int = 1920,
    duration: float = 3.0,
    fps: int = 30,
) -> Path:
    """Generate & cache a looping clumped organic 35mm film grain MP4.

    Synthesizes temporal+uniform noise at half resolution over neutral mid-gray
    (`0x808080`) and upscales 2x with bicubic interpolation so pixels clump into
    realistic celluloid grain ready for FFmpeg `grainmerge` blending.
    """
    w = _even(width)
    h = _even(height)
    fps_int = max(1, int(round(fps)))
    dur = max(0.5, float(duration))
    half_w = _even(max(64, w // 2))
    half_h = _even(max(64, h // 2))

    key = hashlib.sha256(
        f"grain|{ASSET_RECIPE_VERSION}|{w}x{h}|{dur:.3f}|{fps_int}".encode()
    ).hexdigest()[:12]
    out_dir = _assets_root(data_dir) / "grain"
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / f"grain35mm_{w}x{h}_{fps_int}fps_{dur:.1f}s_{key}.mp4"
    if target.is_file() and target.stat().st_size > 0:
        return target

    tmp = out_dir / f".tmp_{uuid.uuid4().hex}_{target.name}"
    try:
        # Half-res noise with stronger luma grain + faint chroma warmth, upscaled 2x bicubic
        vf = (
            f"noise=c0s=13:c0f=t+u:c1s=3:c1f=t+u:c2s=3:c2f=t+u,"
            f"scale={w}:{h}:flags=bicubic,setsar=1"
        )
        base_args = [
            "ffmpeg", "-nostdin", "-v", "error",
            "-f", "lavfi",
            "-i", f"color=c=0x808080:s={half_w}x{half_h}:d={dur:.4f}:r={fps_int}",
            "-vf", vf,
            "-an",
        ]
        bitrate = "36M" if (w * h) > 2_500_000 else "18M"
        _run_ffmpeg_with_vt_fallback(base_args, tmp, bitrate=bitrate)
        tmp.replace(target)
        return target
    finally:
        tmp.unlink(missing_ok=True)


def _render_light_leak_frame(
    small_w: int,
    small_h: int,
    progress: float,
) -> bytes:
    """Render one warm optical amber/gold exposure leak frame (RGB24, screen-ready)."""
    # Asymmetric exposure swell: rises briskly to peak near u=0.42, trails warmly to 0
    if progress <= 0.0 or progress >= 1.0:
        return bytes(small_w * small_h * 3)

    if progress < 0.42:
        env = math.sin((progress / 0.42) * (math.pi * 0.5)) ** 1.5
    else:
        env = math.cos(((progress - 0.42) / 0.58) * (math.pi * 0.5)) ** 1.8
    env = max(0.0, min(1.0, env))

    img = Image.new("RGB", (small_w, small_h), (0, 0, 0))
    draw = ImageDraw.Draw(img, "RGBA")

    # Sweeping multi-lobe warm optical flare (deep amber edge -> warm gold core -> soft cream hotspot)
    sweep = (progress - 0.15) * 1.15
    cx1 = small_w * (0.88 - 0.65 * sweep)
    cy1 = small_h * (0.28 + 0.30 * sweep)
    r1x = small_w * (0.58 + 0.25 * env)
    r1y = small_h * (0.42 + 0.18 * env)

    cx2 = small_w * (0.22 + 0.55 * sweep)
    cy2 = small_h * (0.72 - 0.24 * sweep)
    r2x = small_w * (0.52 + 0.20 * env)
    r2y = small_h * (0.36 + 0.15 * env)

    cx3 = small_w * (0.52 - 0.15 * math.sin(progress * math.pi))
    cy3 = small_h * (0.48 + 0.10 * math.cos(progress * math.pi))
    r3x = small_w * (0.34 + 0.16 * env)
    r3y = small_h * (0.28 + 0.14 * env)

    # Layer 1: Warm crimson-copper outer optical bleed
    a1 = int(round(175 * env))
    draw.ellipse((cx1 - r1x, cy1 - r1y, cx1 + r1x, cy1 + r1y), fill=(215, 76, 26, a1))
    # Layer 2: Rich golden amber secondary flare
    a2 = int(round(195 * env))
    draw.ellipse((cx2 - r2x, cy2 - r2y, cx2 + r2x, cy2 + r2y), fill=(246, 152, 46, a2))
    # Layer 3: Soft warm ivory-gold specular core near peak
    core_env = max(0.0, (env - 0.25) / 0.75) ** 1.3
    a3 = int(round(210 * core_env))
    if a3 > 0:
        draw.ellipse((cx3 - r3x, cy3 - r3y, cx3 + r3x, cy3 + r3y), fill=(255, 224, 158, a3))

    blur_radius = max(8.0, min(small_w, small_h) * 0.16)
    img = img.filter(ImageFilter.GaussianBlur(radius=blur_radius))
    return img.tobytes()


def ensure_light_leak(
    data_dir: os.PathLike | str,
    width: int = 1080,
    height: int = 1920,
    duration: float = 0.4,
    fps: int = 30,
) -> Path:
    """Generate & cache a warm optical amber/gold exposure flash transition clip.

    Starts and ends on pure `#000000` so FFmpeg `blend=all_mode=screen` produces a
    smooth organic film-burn/light-leak bridge across clip transitions with zero pop.
    """
    w = _even(width)
    h = _even(height)
    fps_int = max(1, int(round(fps)))
    dur = max(0.15, float(duration))
    n_frames = max(4, int(round(dur * fps_int)))

    key = hashlib.sha256(
        f"lightleak|{ASSET_RECIPE_VERSION}|{w}x{h}|{n_frames}|{fps_int}".encode()
    ).hexdigest()[:12]
    out_dir = _assets_root(data_dir) / "mattes"
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / f"light_leak_warm_{w}x{h}_{fps_int}fps_{dur:.2f}s_{key}.mp4"
    if target.is_file() and target.stat().st_size > 0:
        return target

    # Render softly at ~1/6 res (even dims) and bicubic-upscale in FFmpeg for silky optical bloom
    small_w = _even(max(96, min(240, w // 6)))
    small_h = _even(max(96, round(small_w * h / w)))

    raw_frames = bytearray()
    denom = max(1, n_frames - 1)
    for idx in range(n_frames):
        u = idx / denom
        raw_frames.extend(_render_light_leak_frame(small_w, small_h, u))

    tmp = out_dir / f".tmp_{uuid.uuid4().hex}_{target.name}"
    try:
        base_args = [
            "ffmpeg", "-nostdin", "-v", "error",
            "-f", "rawvideo",
            "-pixel_format", "rgb24",
            "-video_size", f"{small_w}x{small_h}",
            "-framerate", str(fps_int),
            "-i", "pipe:0",
            "-vf", f"scale={w}:{h}:flags=bicubic,gblur=sigma=6:steps=1,setsar=1",
            "-frames:v", str(n_frames),
            "-an",
        ]
        _run_ffmpeg_with_vt_fallback(base_args, tmp, bitrate="14M", stdin_bytes=bytes(raw_frames))
        tmp.replace(target)
        return target
    finally:
        tmp.unlink(missing_ok=True)


def _write_stereo_wav(
    path: Path,
    left: list[float],
    right: list[float],
    sample_rate: int = SFX_SAMPLE_RATE,
    peak_dbfs: float = -6.0,
) -> None:
    """Remove DC, peak-normalize to `peak_dbfs`, and write 16-bit PCM stereo WAV atomically."""
    n = min(len(left), len(right))
    if n == 0:
        raise ValueError("Cannot write empty SFX waveform")

    # Remove DC offset
    mean_l = sum(left[:n]) / n
    mean_r = sum(right[:n]) / n
    l_clean = [x - mean_l for x in left[:n]]
    r_clean = [x - mean_r for x in right[:n]]

    # Short 3ms edge taper to guarantee zero clicks at file boundaries
    edge = min(n // 4, int(sample_rate * 0.003))
    for i in range(edge):
        g = 0.5 * (1.0 - math.cos(math.pi * i / max(1, edge)))
        l_clean[i] *= g
        r_clean[i] *= g
        l_clean[n - 1 - i] *= g
        r_clean[n - 1 - i] *= g

    peak = max(
        max((abs(x) for x in l_clean), default=0.0),
        max((abs(x) for x in r_clean), default=0.0),
    )
    target_amp = 10.0 ** (peak_dbfs / 20.0)
    scale = (target_amp / peak) if peak > 1e-9 else 0.0

    pcm = array.array("h")
    max_i16 = 32767
    for i in range(n):
        vl = max(-max_i16, min(max_i16, int(round(l_clean[i] * scale * max_i16))))
        vr = max(-max_i16, min(max_i16, int(round(r_clean[i] * scale * max_i16))))
        pcm.append(vl)
        pcm.append(vr)

    tmp = path.parent / f".tmp_{uuid.uuid4().hex}_{path.name}"
    try:
        with wave.open(str(tmp), "wb") as wf:
            wf.setnchannels(2)
            wf.setsampwidth(2)
            wf.setframerate(sample_rate)
            wf.writeframes(pcm.tobytes())
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def _synth_whoosh_soft(sr: int = SFX_SAMPLE_RATE) -> Tuple[list[float], list[float]]:
    """Airy soft cinematic whoosh (~0.38s): sweeping band-passed noise with gentle L->R width."""
    dur = 0.38
    n = int(sr * dur)
    rng = random.Random(1001)
    # 1-pole sweeping lowpass + highpass cascade (band-pass) over stereo-decorrelated noise
    lp_l = lp_r = 0.0
    hp_l = hp_r = 0.0
    prev_l = prev_r = 0.0
    left: list[float] = []
    right: list[float] = []
    for i in range(n):
        u = i / max(1, n - 1)
        # Asymmetric swell peaking near u=0.45
        env = (math.sin(math.pi * (u ** 0.78)) ** 1.65)
        # Sweep center cutoff 260 Hz -> 1250 Hz -> 340 Hz
        fc_lp = 260.0 + 990.0 * (math.sin(math.pi * (u ** 0.85)) ** 1.3)
        fc_hp = 140.0 + 260.0 * math.sin(math.pi * u)
        a_lp = 1.0 - math.exp(-math.tau * fc_lp / sr)
        a_hp = math.exp(-math.tau * fc_hp / sr)

        w_l = rng.uniform(-1.0, 1.0)
        w_r = 0.65 * w_l + 0.35 * rng.uniform(-1.0, 1.0)
        lp_l += a_lp * (w_l - lp_l)
        lp_r += a_lp * (w_r - lp_r)
        hp_l = a_hp * (hp_l + lp_l - prev_l)
        hp_r = a_hp * (hp_r + lp_r - prev_r)
        prev_l, prev_r = lp_l, lp_r

        # Gentle stereo sweep from slightly left to slightly right
        pan_l = 0.85 + 0.15 * (1.0 - u)
        pan_r = 0.85 + 0.15 * u
        # Subtle warm air fundamental
        sub = 0.08 * math.sin(math.tau * (110.0 + 95.0 * u) * (i / sr))
        left.append((hp_l + sub) * env * pan_l)
        right.append((hp_r + sub) * env * pan_r)
    return left, right


def _synth_tick_muted(sr: int = SFX_SAMPLE_RATE) -> Tuple[list[float], list[float]]:
    """Restrained tactile muted UI/wood tick (~0.075s): crisp yet warm, never harsh."""
    dur = 0.075
    n = int(sr * dur)
    rng = random.Random(2002)
    lp = 0.0
    left: list[float] = []
    right: list[float] = []
    for i in range(n):
        t = i / sr
        # 2ms tactile click transient filtered warmly + two damped wooden resonances
        noise_env = math.exp(-t / 0.0022)
        lp += 0.32 * (rng.uniform(-1.0, 1.0) - lp)
        body1 = math.sin(math.tau * 1180.0 * t) * math.exp(-t / 0.011)
        body2 = 0.45 * math.sin(math.tau * 2460.0 * t + 0.4) * math.exp(-t / 0.0065)
        low = 0.35 * math.sin(math.tau * 420.0 * t) * math.exp(-t / 0.016)
        attack = 1.0 - math.exp(-t / 0.0005)
        sig = attack * (0.55 * body1 + 0.30 * body2 + 0.30 * low + 0.35 * lp * noise_env)
        # Micro stereo Haas feel via slight harmonic phase offset
        sig_r = attack * (
            0.55 * math.sin(math.tau * 1180.0 * t + 0.08) * math.exp(-t / 0.011)
            + 0.30 * 0.45 * math.sin(math.tau * 2460.0 * t + 0.55) * math.exp(-t / 0.0065)
            + 0.30 * low
            + 0.35 * lp * noise_env
        )
        left.append(sig)
        right.append(sig_r)
    return left, right


def _synth_pop_subtle(sr: int = SFX_SAMPLE_RATE) -> Tuple[list[float], list[float]]:
    """Gentle subtle pitch-up bubble pop (~0.11s) for clean card reveals."""
    dur = 0.11
    n = int(sr * dur)
    phase_l = 0.0
    phase_r = 0.05
    left: list[float] = []
    right: list[float] = []
    for i in range(n):
        t = i / sr
        # Smooth upward frequency glide 210 Hz -> 430 Hz
        freq = 210.0 + 220.0 * (1.0 - math.exp(-t / 0.018))
        phase_l += math.tau * freq / sr
        phase_r += math.tau * (freq * 1.003) / sr
        env = (1.0 - math.exp(-t / 0.0035)) * math.exp(-t / 0.022)
        tone_l = math.sin(phase_l) + 0.18 * math.sin(2.0 * phase_l)
        tone_r = math.sin(phase_r) + 0.18 * math.sin(2.0 * phase_r)
        left.append(tone_l * env)
        right.append(tone_r * env)
    return left, right


def _synth_riser_soft(sr: int = SFX_SAMPLE_RATE) -> Tuple[list[float], list[float]]:
    """Warm restrained editorial breath riser (~0.65s) swelling smoothly to a clean cut."""
    dur = 0.65
    n = int(sr * dur)
    rng = random.Random(4004)
    lp_l = lp_r = 0.0
    phase1 = 0.0
    phase2 = 0.0
    left: list[float] = []
    right: list[float] = []
    for i in range(n):
        u = i / max(1, n - 1)
        # Exponential crescendo peaking at u=0.92 then fast clean tail
        if u < 0.92:
            env = (u / 0.92) ** 2.1
        else:
            env = math.cos(((u - 0.92) / 0.08) * (math.pi * 0.5)) ** 1.4
        fc = 180.0 + 1850.0 * (u ** 1.8)
        a_lp = 1.0 - math.exp(-math.tau * fc / sr)
        w_l = rng.uniform(-1.0, 1.0)
        w_r = 0.55 * w_l + 0.45 * rng.uniform(-1.0, 1.0)
        lp_l += a_lp * (w_l - lp_l)
        lp_r += a_lp * (w_r - lp_r)

        # Warm harmonic pad fifths rising gently underneath
        f1 = 165.0 + 75.0 * (u ** 1.5)
        f2 = f1 * 1.498
        phase1 += math.tau * f1 / sr
        phase2 += math.tau * f2 / sr
        pad = 0.24 * math.sin(phase1) + 0.14 * math.sin(phase2)
        left.append((0.68 * lp_l + pad) * env)
        right.append((0.68 * lp_r + pad) * env)
    return left, right


def _synth_thump_soft(sr: int = SFX_SAMPLE_RATE) -> Tuple[list[float], list[float]]:
    """Warm sub-bass editorial thump (~0.24s) for depth titles & strong hook anchors."""
    dur = 0.24
    n = int(sr * dur)
    phase = 0.0
    left: list[float] = []
    right: list[float] = []
    for i in range(n):
        t = i / sr
        freq = 46.0 + 78.0 * math.exp(-t / 0.026)
        phase += math.tau * freq / sr
        attack = 1.0 - math.exp(-t / 0.004)
        decay = math.exp(-t / 0.058)
        sub = math.sin(phase)
        warmth = 0.22 * math.sin(2.0 * phase + 0.3) * math.exp(-t / 0.028)
        sig = attack * decay * (sub + warmth)
        # Keep low end tightly centered in stereo
        left.append(sig)
        right.append(sig)
    return left, right


_SFX_SYNTHS = {
    "whoosh_soft": _synth_whoosh_soft,
    "tick_muted": _synth_tick_muted,
    "pop_subtle": _synth_pop_subtle,
    "riser_soft": _synth_riser_soft,
    "thump_soft": _synth_thump_soft,
}


def ensure_sfx_kit(
    data_dir: os.PathLike | str,
    *,
    prefer_studio_v3: bool = True,
) -> Dict[str, Path]:
    """Return paths for all 5 canonical Sadeq Studio SFX cues.

    Prefers real cached ElevenLabs `studio-v3` Foley WAVs under
    `<data_dir>/sfx-library/studio-v3/` whenever present, falling back to
    deterministic procedural 48 kHz stereo WAVs under
    `<data_dir>/.render-cache/assets/sfx/` only if offline/uncached.

    Returns mapping `{preset_name: Path}` for:
      `whoosh_soft`, `tick_muted`, `pop_subtle`, `riser_soft`, `thump_soft`.
    """
    sfx_dir = _assets_root(data_dir) / "sfx"
    sfx_dir.mkdir(parents=True, exist_ok=True)
    out: Dict[str, Path] = {}
    for name in SFX_NAMES:
        if prefer_studio_v3:
            studio_wav = _resolve_studio_v3_wav(name, data_dir)
            if studio_wav is not None:
                out[name] = studio_wav
                continue
        wav_path = sfx_dir / f"{name}.wav"
        if not wav_path.is_file() or wav_path.stat().st_size < 44:
            left, right = _SFX_SYNTHS[name](SFX_SAMPLE_RATE)
            _write_stereo_wav(wav_path, left, right, sample_rate=SFX_SAMPLE_RATE, peak_dbfs=-6.0)
        out[name] = wav_path
    return out


def resolve_sfx_path(
    preset: Optional[str],
    data_dir: os.PathLike | str,
    *,
    prefer_studio_v3: bool = True,
) -> Optional[Path]:
    """Resolve an SFX preset name (studio-v3 cue or canonical alias) to its cached local WAV path.

    Automatically resolves to `<data_dir>/sfx-library/studio-v3/` real ElevenLabs
    Foley WAVs whenever cached, falling back to procedural synthesis only if uncached.
    """
    if not preset:
        return None
    raw_str = str(preset).strip()
    if raw_str.lower().startswith("wyzowl:"):
        return _resolve_wyzowl_wav(raw_str, data_dir)
    normalized = raw_str.lower().replace("-", "_").replace(".wav", "")
    if prefer_studio_v3:
        direct_studio = _resolve_studio_v3_wav(normalized, data_dir)
        if direct_studio is not None:
            return direct_studio
    canonical = SFX_ALIASES.get(normalized)
    if canonical:
        kit = ensure_sfx_kit(data_dir, prefer_studio_v3=prefer_studio_v3)
        return kit.get(canonical)
    return _resolve_wyzowl_wav(raw_str, data_dir)
