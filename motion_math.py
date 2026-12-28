"""Deterministic analytical motion physics, asymmetric easing, handheld drift,
and 180-degree shutter-angle directional motion blur for Sadeq Studio.

All curves are closed-form functions of time `t` (seconds) so any frame can be
seeked or rendered independently without stateful frame drift. Works with both
Pillow RGBA Images and optional NumPy RGBA arrays.
"""
from __future__ import annotations

import math
from typing import Any, Dict, Iterable, List, Optional, Tuple, Union

try:
    from PIL import Image  # type: ignore
except ImportError:
    Image = None  # type: ignore

try:
    import numpy as np  # type: ignore
except ImportError:
    np = None  # type: ignore


# Curated damped-spring presets: (natural frequency omega rad/s, damping ratio zeta)
SPRING_PRESETS: Dict[str, Tuple[float, float]] = {
    "editorial_settle": (18.0, 0.92),  # near-zero overshoot, luxury/editorial feel
    "snappy_card": (24.0, 0.78),       # crisp ~3% settle, modern product/UI cards
    "kinetic_pop": (28.0, 0.62),       # energetic ~8% bounce for emphasis hooks
}

# Asymmetric cubic-bezier control points (x1, y1, x2, y2)
# Exits are intentionally 40-50% faster than entrances so layers clear cleanly.
EXPO_OUT: Tuple[float, float, float, float] = (0.16, 1.0, 0.30, 1.0)
EXPO_IN: Tuple[float, float, float, float] = (0.70, 0.0, 0.84, 0.0)
IN_OUT_QUART: Tuple[float, float, float, float] = (0.76, 0.0, 0.24, 1.0)
EASE_OUT_CUBIC: Tuple[float, float, float, float] = (0.33, 1.0, 0.68, 1.0)
EASE_IN_CUBIC: Tuple[float, float, float, float] = (0.32, 0.0, 0.67, 0.0)

DEFAULT_ENTER_SEC = 0.26  # within 220-320ms editorial sweet spot
DEFAULT_EXIT_SEC = 0.135  # within 110-160ms (~48% faster than enter)

# Named Disney semantic motion curves for intent-driven choreography
DISNEY_CURVES: Dict[str, Dict[str, Any]] = {
    "enter": {
        "kind": "bezier",
        "bezier": EXPO_OUT,
        "spring": "snappy_card",
        "default_duration": DEFAULT_ENTER_SEC,
        "description": "Fast snappy entrance (ExpoOut / snappy_card spring settle)",
    },
    "exit": {
        "kind": "bezier",
        "bezier": EXPO_IN,
        "spring": None,
        "default_duration": DEFAULT_EXIT_SEC,
        "description": "40-50% faster exit clearing (ExpoIn)",
    },
    "move": {
        "kind": "bezier",
        "bezier": IN_OUT_QUART,
        "spring": None,
        "default_duration": 0.36,
        "description": "Smooth S-curve repositioning (InOutQuart)",
    },
    "settle": {
        "kind": "spring",
        "bezier": EASE_OUT_CUBIC,
        "spring": "editorial_settle",
        "default_duration": 0.36,
        "description": "High-damping editorial settle with near-zero overshoot",
    },
}

# Canonical optical depth plane coordinates for smooth rack-focus transitions
DEPTH_PLANE_POSITIONS: Dict[str, float] = {
    "background": 0.0,
    "behind_subject": 0.0,
    "subject": 1.0,
    "front": 2.0,
    "foreground": 2.0,
}


def clamp(value: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return lo if value < lo else hi if value > hi else value


def _resolve_spring(
    preset: str = "snappy_card",
    omega: Optional[float] = None,
    zeta: Optional[float] = None,
) -> Tuple[float, float]:
    base_omega, base_zeta = SPRING_PRESETS.get(preset, SPRING_PRESETS["snappy_card"])
    w = float(base_omega if omega is None else omega)
    z = float(base_zeta if zeta is None else zeta)
    if w <= 0.0:
        raise ValueError(f"Spring natural frequency omega must be > 0, got {w}")
    if z <= 0.0:
        raise ValueError(f"Spring damping ratio zeta must be > 0, got {z}")
    return w, z


def spring_eval(
    t: float,
    preset: str = "snappy_card",
    omega: Optional[float] = None,
    zeta: Optional[float] = None,
) -> Tuple[float, float]:
    """Closed-form unit step response `(s(t), ds/dt)` of a damped harmonic oscillator.

    Starts at `s(0) = 0, ds/dt(0) = 0` and converges to `s(inf) = 1, ds/dt(inf) = 0`.
    Handles underdamped (zeta < 1), critically damped (zeta == 1), and overdamped
    (zeta > 1) regimes analytically for exact frame-accurate seeking.
    """
    if t <= 0.0:
        return 0.0, 0.0
    w, z = _resolve_spring(preset, omega, zeta)
    # Fast convergence cutoff when exp(-z*w*t) is below double-precision noise
    decay_arg = z * w * t
    if decay_arg > 36.0:
        return 1.0, 0.0

    if abs(z - 1.0) < 1e-6:
        # Critically damped: s(t) = 1 - e^(-wt)(1 + wt), s'(t) = w^2 * t * e^(-wt)
        e = math.exp(-w * t)
        pos = 1.0 - e * (1.0 + w * t)
        vel = (w * w) * t * e
        return pos, vel

    if z < 1.0:
        # Underdamped:
        # wd = w * sqrt(1 - z^2)
        # s(t)  = 1 - e^(-z*w*t) * (cos(wd*t) + (z/sqrt(1-z^2))*sin(wd*t))
        # s'(t) = (w / sqrt(1 - z^2)) * e^(-z*w*t) * sin(wd*t)
        root = math.sqrt(1.0 - z * z)
        wd = w * root
        e = math.exp(-decay_arg)
        c = math.cos(wd * t)
        s = math.sin(wd * t)
        pos = 1.0 - e * (c + (z / root) * s)
        vel = (w / root) * e * s
        return pos, vel

    # Overdamped (z > 1):
    # alpha = w * sqrt(z^2 - 1), r1 = -z*w + alpha, r2 = -z*w - alpha
    # s(t)  = 1 - (r1*e^(r2*t) - r2*e^(r1*t)) / (r1 - r2)
    # s'(t) = (w^2 / (2*alpha)) * (e^(r1*t) - e^(r2*t))
    alpha = w * math.sqrt(z * z - 1.0)
    r1 = -z * w + alpha
    r2 = -z * w - alpha
    e1 = math.exp(r1 * t)
    e2 = math.exp(r2 * t)
    pos = 1.0 - (r1 * e2 - r2 * e1) / (2.0 * alpha)
    vel = (w * w / (2.0 * alpha)) * (e1 - e2)
    return pos, vel


def spring_value(
    t: float,
    preset: str = "snappy_card",
    omega: Optional[float] = None,
    zeta: Optional[float] = None,
) -> float:
    return spring_eval(t, preset=preset, omega=omega, zeta=zeta)[0]


def spring_velocity(
    t: float,
    preset: str = "snappy_card",
    omega: Optional[float] = None,
    zeta: Optional[float] = None,
) -> float:
    return spring_eval(t, preset=preset, omega=omega, zeta=zeta)[1]


def spring_settle_time(
    preset: str = "snappy_card",
    omega: Optional[float] = None,
    zeta: Optional[float] = None,
    epsilon: float = 0.002,
) -> float:
    """Conservative upper-bound time (seconds) after which spring is settled within epsilon."""
    w, z = _resolve_spring(preset, omega, zeta)
    effective_decay = z * w if z <= 1.0 else (z - math.sqrt(z * z - 1.0)) * w
    return math.log(1.0 / max(1e-6, epsilon)) / max(1e-3, effective_decay)


def _bezier_axis(s: float, p1: float, p2: float) -> float:
    inv = 1.0 - s
    return 3.0 * inv * inv * s * p1 + 3.0 * inv * s * s * p2 + s * s * s


def _bezier_axis_deriv(s: float, p1: float, p2: float) -> float:
    inv = 1.0 - s
    return 3.0 * inv * inv * p1 + 6.0 * inv * s * (p2 - p1) + 3.0 * s * s * (1.0 - p2)


def cubic_bezier_with_derivative(
    u: float,
    x1: float,
    y1: float,
    x2: float,
    y2: float,
) -> Tuple[float, float]:
    """Evaluate 1D CSS cubic-bezier `(y(u), dy/du)` for `u in [0, 1]`."""
    if u <= 0.0:
        dx0 = 3.0 * x1
        dy0 = 3.0 * y1
        return 0.0, (dy0 / dx0 if dx0 > 1e-6 else 0.0)
    if u >= 1.0:
        dx1 = 3.0 * (1.0 - x2)
        dy1 = 3.0 * (1.0 - y2)
        return 1.0, (dy1 / dx1 if dx1 > 1e-6 else 0.0)

    # Solve B_x(s) = u via guarded Newton-Raphson + bisection fallback
    lo, hi = 0.0, 1.0
    s = u
    for _ in range(12):
        x = _bezier_axis(s, x1, x2)
        err = x - u
        if abs(err) < 1e-7:
            break
        if err < 0.0:
            lo = s
        else:
            hi = s
        dx = _bezier_axis_deriv(s, x1, x2)
        if dx > 1e-6:
            cand = s - err / dx
            s = cand if lo < cand < hi else 0.5 * (lo + hi)
        else:
            s = 0.5 * (lo + hi)

    y = _bezier_axis(s, y1, y2)
    dx = _bezier_axis_deriv(s, x1, x2)
    dy = _bezier_axis_deriv(s, y1, y2)
    slope = dy / dx if dx > 1e-6 else 0.0
    return y, slope


def cubic_bezier(u: float, x1: float, y1: float, x2: float, y2: float) -> float:
    return cubic_bezier_with_derivative(u, x1, y1, x2, y2)[0]


def ease_enter(
    t: float,
    duration: float = DEFAULT_ENTER_SEC,
    curve: Tuple[float, float, float, float] = EXPO_OUT,
) -> Tuple[float, float]:
    """Asymmetric entrance curve (default ExpoOut, 220-320ms) returning `(value, d/dt)`."""
    if duration <= 1e-6:
        return (1.0 if t >= 0.0 else 0.0), 0.0
    if t <= 0.0:
        return 0.0, 0.0
    if t >= duration:
        return 1.0, 0.0
    u = t / duration
    y, dy_du = cubic_bezier_with_derivative(u, *curve)
    return y, dy_du / duration


def ease_exit(
    t_into_exit: float,
    duration: float = DEFAULT_EXIT_SEC,
    curve: Tuple[float, float, float, float] = EXPO_IN,
) -> Tuple[float, float]:
    """Asymmetric exit curve (default ExpoIn, 110-160ms — 40-50% faster than enter).

    `t_into_exit` runs from `0` (start of exit) to `duration` (fully gone).
    Returns `(progress_0_to_1, dprogress/dt)` where `1 - progress` is remaining visibility.
    """
    if duration <= 1e-6:
        return (1.0 if t_into_exit > 0.0 else 0.0), 0.0
    if t_into_exit <= 0.0:
        return 0.0, 0.0
    if t_into_exit >= duration:
        return 1.0, 0.0
    u = t_into_exit / duration
    y, dy_du = cubic_bezier_with_derivative(u, *curve)
    return y, dy_du / duration


def asymmetric_exit_duration(enter_duration: float) -> float:
    """Compute exit duration 45-48% faster than enter, clamped to 110-160ms."""
    if enter_duration <= 0.0:
        return 0.0
    return clamp(enter_duration * 0.52, 0.11, 0.16)


def asymmetric_envelope(
    local_t: float,
    total_duration: float,
    enter_duration: float = DEFAULT_ENTER_SEC,
    exit_duration: Optional[float] = None,
    spring_preset: Optional[str] = None,
) -> Dict[str, Union[float, str, bool]]:
    """Evaluate complete enter / hold / exit envelope at `local_t` inside `[0, total_duration]`.

    Returns dict with:
      - `enter_p`, `enter_v`: entrance progress (~0..1, may overshoot with spring) & velocity (1/s)
      - `exit_p`, `exit_v`: exit progress (0..1) & velocity (1/s)
      - `alpha`: clamped opacity factor in [0, 1]
      - `phase`: `'before' | 'enter' | 'hold' | 'exit' | 'after'`
      - `settled`: True when completely in steady-state hold (safe for frame caching)
    """
    if local_t < 0.0:
        return {
            "enter_p": 0.0, "enter_v": 0.0,
            "exit_p": 0.0, "exit_v": 0.0,
            "alpha": 0.0, "phase": "before", "settled": False,
        }
    if local_t >= total_duration:
        return {
            "enter_p": 1.0, "enter_v": 0.0,
            "exit_p": 1.0, "exit_v": 0.0,
            "alpha": 0.0, "phase": "after", "settled": False,
        }

    eff_exit = asymmetric_exit_duration(enter_duration) if exit_duration is None else float(exit_duration)
    eff_enter = min(max(0.0, float(enter_duration)), total_duration * 0.55)
    eff_exit = min(max(0.0, eff_exit), total_duration * 0.45)

    if spring_preset and spring_preset in SPRING_PRESETS:
        enter_p, enter_v = spring_eval(local_t, preset=spring_preset)
        # Opacity fades crisply using ExpoOut over eff_enter so it never overshoots > 1
        alpha_in, _ = ease_enter(local_t, eff_enter)
        enter_done = local_t >= max(eff_enter, spring_settle_time(spring_preset))
    else:
        enter_p, enter_v = ease_enter(local_t, eff_enter)
        alpha_in = enter_p
        enter_done = local_t >= eff_enter

    exit_start = total_duration - eff_exit
    if eff_exit > 1e-6 and local_t > exit_start:
        exit_p, exit_v = ease_exit(local_t - exit_start, eff_exit)
        alpha_out = 1.0 - exit_p
        phase = "exit"
    else:
        exit_p, exit_v = 0.0, 0.0
        alpha_out = 1.0
        phase = "hold" if enter_done else "enter"

    alpha = clamp(min(alpha_in, alpha_out), 0.0, 1.0)
    settled = phase == "hold" and alpha >= 0.999
    return {
        "enter_p": enter_p,
        "enter_v": enter_v,
        "exit_p": exit_p,
        "exit_v": exit_v,
        "alpha": alpha,
        "phase": phase,
        "settled": settled,
    }


def _seed_phases(seed: Union[int, str, float]) -> Tuple[float, float, float, float, float, float]:
    """Deterministic irrational-spaced phase offsets from arbitrary seed."""
    if isinstance(seed, str):
        h = 2166136261
        for ch in seed.encode("utf-8"):
            h = ((h ^ ch) * 16777619) & 0xFFFFFFFF
        s = float(h)
    else:
        s = float(seed)
    phi = 1.618033988749895
    return (
        (s * 1.13 + 0.37) * math.tau % math.tau,
        (s * phi + 1.91) * math.tau % math.tau,
        (s * 2.41 + 3.17) * math.tau % math.tau,
        (s * 3.73 + 0.83) * math.tau % math.tau,
        (s * 5.09 + 2.53) * math.tau % math.tau,
        (s * 6.31 + 4.19) * math.tau % math.tau,
    )


def drift_xy_rot(
    t: float,
    amp_pct: float = 0.45,
    freq_hz: float = 0.28,
    seed: Union[int, str, float] = 0,
) -> Tuple[float, float, float]:
    """2-octave continuous handheld organic drift `(dx_pct, dy_pct, rot_deg)`.

    - Octave 1: low-frequency sway (`freq_hz`, amplitude `amp_pct`)
    - Octave 2: micro-float (~3.036x `freq_hz`, amplitude `0.27 * amp_pct`)
    Incommensurate frequency ratios keep motion organic and non-robotic over long takes.
    """
    if amp_pct == 0.0 or freq_hz == 0.0:
        return 0.0, 0.0, 0.0

    p1, p2, p3, p4, p5, p6 = _seed_phases(seed)
    w1 = math.tau * freq_hz
    # Incommensurate secondary octave (~0.85 Hz when base is 0.28 Hz)
    w2 = math.tau * (freq_hz * 3.035714)
    # Slightly offset Y primary frequency to produce organic figure-8 Lissajous wander
    w1_y = w1 * 0.873
    w2_y = w2 * 1.117
    w_rot = w1 * 0.719

    # Normalize combined peak amplitude so total excursion stays bounded near +/- amp_pct
    a1 = amp_pct * 0.78
    a2 = amp_pct * 0.22

    dx_pct = a1 * math.sin(w1 * t + p1) + a2 * math.sin(w2 * t + p2)
    dy_pct = a1 * math.sin(w1_y * t + p3) + a2 * math.cos(w2_y * t + p4)

    # Rotation scales proportionally (~ +/-0.18 deg when amp_pct == 0.45)
    rot_amp = 0.18 * (amp_pct / 0.45)
    rot_deg = rot_amp * (0.75 * math.sin(w_rot * t + p5) + 0.25 * math.cos(w2 * 0.63 * t + p6))
    return dx_pct, dy_pct, rot_deg


def _motion_blur_numpy(
    arr: "np.ndarray",
    dx_span: float,
    dy_span: float,
    samples: int,
    expand: bool,
) -> Union["np.ndarray", Tuple["np.ndarray", int, int]]:
    h, w, c = arr.shape
    assert c == 4, "Expected RGBA array (H, W, 4)"

    pad_x = int(math.ceil(abs(dx_span) * 0.5)) + 1 if expand else 0
    pad_y = int(math.ceil(abs(dy_span) * 0.5)) + 1 if expand else 0
    out_h = h + 2 * pad_y
    out_w = w + 2 * pad_x

    # Premultiply alpha for halo-free temporal accumulation
    src_f = arr.astype(np.float32)
    alpha = src_f[..., 3:4] / 255.0
    premul = np.empty_like(src_f)
    premul[..., :3] = src_f[..., :3] * alpha
    premul[..., 3:4] = src_f[..., 3:4]

    acc = np.zeros((out_h, out_w, 4), dtype=np.float32)
    denom = max(1, samples - 1)
    for i in range(samples):
        frac = (i / denom) - 0.5  # [-0.5 .. +0.5] centered on 180-deg shutter
        sx = int(round(frac * dx_span)) + pad_x
        sy = int(round(frac * dy_span)) + pad_y

        dst_x0 = max(0, sx)
        dst_y0 = max(0, sy)
        dst_x1 = min(out_w, sx + w)
        dst_y1 = min(out_h, sy + h)
        if dst_x1 <= dst_x0 or dst_y1 <= dst_y0:
            continue
        src_x0 = dst_x0 - sx
        src_y0 = dst_y0 - sy
        src_x1 = src_x0 + (dst_x1 - dst_x0)
        src_y1 = src_y0 + (dst_y1 - dst_y0)
        acc[dst_y0:dst_y1, dst_x0:dst_x1] += premul[src_y0:src_y1, src_x0:src_x1]

    acc /= float(samples)
    out = np.zeros((out_h, out_w, 4), dtype=np.uint8)
    a_out = acc[..., 3]
    mask = a_out > 0.5
    if np.any(mask):
        inv_a = 255.0 / np.maximum(a_out[mask], 1e-4)
        out[mask, 0] = np.clip(acc[mask, 0] * inv_a, 0, 255).astype(np.uint8)
        out[mask, 1] = np.clip(acc[mask, 1] * inv_a, 0, 255).astype(np.uint8)
        out[mask, 2] = np.clip(acc[mask, 2] * inv_a, 0, 255).astype(np.uint8)
        out[mask, 3] = np.clip(a_out[mask], 0, 255).astype(np.uint8)
    if expand:
        return out, pad_x, pad_y
    return out


def _motion_blur_pillow(
    img: Any,
    dx_span: float,
    dy_span: float,
    samples: int,
    expand: bool,
) -> Any:
    """Fast pure-Pillow 5-sample premultiplied directional motion blur."""
    rgba = img if img.mode == "RGBA" else img.convert("RGBA")
    w, h = rgba.size
    pad_x = int(math.ceil(abs(dx_span) * 0.5)) + 1 if expand else 0
    pad_y = int(math.ceil(abs(dy_span) * 0.5)) + 1 if expand else 0
    out_w = w + 2 * pad_x
    out_h = h + 2 * pad_y

    # Use Pillow's C `convert('RGBa')` (premultiplied alpha) for halo-free blending!
    premul = rgba.convert("RGBa")
    pr, pg, pb, pa = premul.split()

    # Accumulate via weighted iterative Pillow blend in C (`Image.blend`)
    # Average of N samples: blend(acc, sample_i, 1/(i+1)) is exact running mean!
    acc_r = acc_g = acc_b = acc_a = None
    denom = max(1, samples - 1)
    for i in range(samples):
        frac = (i / denom) - 0.5
        sx = int(round(frac * dx_span)) + pad_x
        sy = int(round(frac * dy_span)) + pad_y
        # Shift each channel cleanly into an (out_w, out_h) frame
        sr = Image.new("L", (out_w, out_h), 0)
        sg = Image.new("L", (out_w, out_h), 0)
        sb = Image.new("L", (out_w, out_h), 0)
        sa = Image.new("L", (out_w, out_h), 0)
        sr.paste(pr, (sx, sy))
        sg.paste(pg, (sx, sy))
        sb.paste(pb, (sx, sy))
        sa.paste(pa, (sx, sy))
        if i == 0:
            acc_r, acc_g, acc_b, acc_a = sr, sg, sb, sa
        else:
            weight = 1.0 / (i + 1)
            acc_r = Image.blend(acc_r, sr, weight)
            acc_g = Image.blend(acc_g, sg, weight)
            acc_b = Image.blend(acc_b, sb, weight)
            acc_a = Image.blend(acc_a, sa, weight)

    merged_premul = Image.merge("RGBa", (acc_r, acc_g, acc_b, acc_a))
    result = merged_premul.convert("RGBA")
    if expand:
        return result, pad_x, pad_y
    return result


def directional_motion_blur(
    sprite: Any,
    vx_px_s: float,
    vy_px_s: float,
    fps: float = 30.0,
    samples: int = 5,
    velocity_threshold: float = 180.0,
    shutter_angle: float = 180.0,
    max_blur_px: float = 48.0,
    expand: bool = False,
) -> Any:
    """5-sample 180-degree shutter-angle directional motion blur over RGBA sprites.

    Supports both `PIL.Image.Image` and `numpy.ndarray` (H, W, 4) buffers.
    When `hypot(vx_px_s, vy_px_s) < velocity_threshold`, returns the input sprite
    untouched (or `(sprite, 0, 0)` when `expand=True`) with zero overhead.
    """
    speed = math.hypot(vx_px_s, vy_px_s)
    if speed < velocity_threshold or samples < 2 or fps <= 0.0 or shutter_angle <= 0.0:
        return (sprite, 0, 0) if expand else sprite

    shutter_sec = (shutter_angle / 360.0) / fps
    dx_span = vx_px_s * shutter_sec
    dy_span = vy_px_s * shutter_sec
    span = math.hypot(dx_span, dy_span)
    if span < 1.25:
        return (sprite, 0, 0) if expand else sprite
    if span > max_blur_px:
        ratio = max_blur_px / span
        dx_span *= ratio
        dy_span *= ratio

    is_numpy = np is not None and isinstance(sprite, np.ndarray)
    if is_numpy:
        return _motion_blur_numpy(sprite, dx_span, dy_span, int(samples), expand)
    if Image is None or not isinstance(sprite, Image.Image):
        raise TypeError(f"Expected PIL.Image.Image or numpy.ndarray, got {type(sprite).__name__}")

    if np is not None:
        rgba = sprite if sprite.mode == "RGBA" else sprite.convert("RGBA")
        res = _motion_blur_numpy(np.asarray(rgba), dx_span, dy_span, int(samples), expand)
        if expand:
            arr_out, px, py = res
            return Image.fromarray(arr_out, mode="RGBA"), px, py
        return Image.fromarray(res, mode="RGBA")

    return _motion_blur_pillow(sprite, dx_span, dy_span, int(samples), expand)


# ---------------------------------------------------------------------------
# Disney Motion Principles, Velocity-Driven SFX Planning, and Rack-Focus Depth
# ---------------------------------------------------------------------------
def eval_disney_curve(
    curve_name: str,
    u: float,
    duration: Optional[float] = None,
) -> Tuple[float, float]:
    """Evaluate a named semantic curve from `DISNEY_CURVES` at normalized `u in [0, 1]`.

    Returns `(value, dy_du)` with exact endpoint continuity at `u=0` and `u=1`.
    """
    if curve_name not in DISNEY_CURVES:
        raise ValueError(f"Unknown Disney curve {curve_name!r}; expected one of {tuple(DISNEY_CURVES)}")
    if u <= 0.0:
        return 0.0, 0.0
    if u >= 1.0:
        return 1.0, 0.0

    spec = DISNEY_CURVES[curve_name]
    if spec["kind"] == "spring" and spec.get("spring"):
        preset = str(spec["spring"])
        dur = float(duration if duration is not None else spec["default_duration"])
        dur = max(1e-4, dur)
        # Evaluate damped spring across [0, dur] normalized cleanly to reach 1.0 at u=1
        end_val, _ = spring_eval(dur, preset=preset)
        val, vel = spring_eval(u * dur, preset=preset)
        norm = end_val if abs(end_val) > 1e-6 else 1.0
        return val / norm, (vel * dur) / norm

    bezier = spec["bezier"]
    return cubic_bezier_with_derivative(u, *bezier)


def anticipation_ease(u: float, pullback: float = 0.10) -> float:
    """Disney anticipation easing: brief counter-movement before launch.

    Strictly C1-continuous across `[0, 1]` with zero discontinuity at `u=0` (`0.0`)
    and `u=1` (`1.0`). When `pullback > 0`, smoothly dips to `-pullback` during
    the anticipation phase before launching crisply to `1.0`.
    """
    if u <= 0.0:
        return 0.0
    if u >= 1.0:
        return 1.0

    p = clamp(float(pullback), 0.0, 0.45)
    if p <= 1e-9:
        return cubic_bezier(u, *EXPO_OUT)

    # Phase 1 [0, a]: smoothstep counter-movement from 0 down to -p (zero slope at both ends)
    # Phase 2 [a, 1]: C1-joined rapid launch from -p to 1.0 (zero slope at both ends)
    a = 0.22
    if u <= a:
        s = u / a
        return -p * (3.0 * s * s - 2.0 * s * s * s)

    r = (u - a) / (1.0 - a)
    launch = cubic_bezier(r, 0.22, 0.0, 0.20, 1.0)
    return -p + (1.0 + p) * launch


def squash_stretch(
    velocity_norm: float,
    max_amount: float = 0.12,
    axis: str = "y",
) -> Tuple[float, float]:
    """Disney squash-and-stretch with strict volume preservation (`scale_x * scale_y == 1.0`).

    `velocity_norm` is normalized speed (0 = rest, >=1 = full stretch cap).
    Stretches along the motion `axis` (`'y'` or `'x'`) and compresses the
    perpendicular axis by exact reciprocal `1 / factor` so area/volume is invariant.
    """
    amt = clamp(float(max_amount), 0.0, 0.5)
    mag = clamp(abs(float(velocity_norm)), 0.0, 1.0)
    if amt <= 1e-12 or mag <= 1e-12:
        return 1.0, 1.0

    factor = 1.0 + amt * mag
    inv = 1.0 / factor
    if str(axis).strip().lower() == "x":
        return factor, inv
    return inv, factor


def follow_through(
    t: float,
    duration: float,
    lag_sec: float = 0.06,
    preset: str = "snappy_card",
) -> float:
    """Disney follow-through / overlapping action delayed trailing progress.

    Returns `0.0` while `t <= lag_sec`, then smoothly follows the primary
    motion using `preset` (any `SPRING_PRESETS` or `DISNEY_CURVES` key) and
    converges cleanly to `1.0`.
    """
    lag = max(0.0, float(lag_sec))
    t_eff = float(t) - lag
    if t_eff <= 0.0:
        return 0.0

    dur = float(duration)
    if dur <= 1e-6:
        return 1.0

    if preset in SPRING_PRESETS:
        # Map duration to spring's natural settle timescale so duration scales pacing cleanly
        nominal = spring_settle_time(preset, epsilon=0.01)
        t_scaled = t_eff * (nominal / dur)
        return spring_value(t_scaled, preset=preset)

    if preset in DISNEY_CURVES:
        u = clamp(t_eff / dur, 0.0, 1.0)
        return eval_disney_curve(preset, u, duration=dur)[0]

    nominal = spring_settle_time("snappy_card", epsilon=0.01)
    return spring_value(t_eff * (nominal / dur), preset="snappy_card")


def arc_position(
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    u: float,
    arc_px: float = 24.0,
) -> Tuple[float, float]:
    """Organic quadratic Bezier arc trajectory from `(x0, y0)` to `(x1, y1)`.

    At `u=0` returns `(x0, y0)`; at `u=1` returns `(x1, y1)`; at `u=0.5` bows
    perpendicularly away from the straight line by exactly `arc_px` pixels.
    """
    u_c = clamp(float(u), 0.0, 1.0)
    if u_c <= 0.0:
        return float(x0), float(y0)
    if u_c >= 1.0:
        return float(x1), float(y1)

    dx = float(x1) - float(x0)
    dy = float(y1) - float(y0)
    dist = math.hypot(dx, dy)
    if dist > 1e-6:
        nx, ny = -dy / dist, dx / dist
        # Prefer upward lift (negative screen Y) for positive arc_px on horizontal moves
        if ny > 1e-6 or (abs(ny) <= 1e-6 and nx < 0.0):
            nx, ny = -nx, -ny
    else:
        nx, ny = 0.0, -1.0

    mx = 0.5 * (float(x0) + float(x1))
    my = 0.5 * (float(y0) + float(y1))
    # Control point offset by 2*arc_px yields exact arc_px displacement at u=0.5
    cx = mx + 2.0 * float(arc_px) * nx
    cy = my + 2.0 * float(arc_px) * ny

    inv = 1.0 - u_c
    px = inv * inv * float(x0) + 2.0 * inv * u_c * cx + u_c * u_c * float(x1)
    py = inv * inv * float(y0) + 2.0 * inv * u_c * cy + u_c * u_c * float(y1)
    return px, py


def stagger_delays(
    count: int,
    per_item_sec: float = 0.08,
    max_total_sec: float = 0.45,
) -> List[float]:
    """Budgeted stagger delay schedule capped so total span never exceeds `max_total_sec`."""
    n = int(count)
    if n <= 0:
        return []
    if n == 1:
        return [0.0]

    per = max(0.0, float(per_item_sec))
    budget = max(0.0, float(max_total_sec))
    step = min(per, budget / float(n - 1))
    delays = [min(budget, round(i * step, 6)) for i in range(n)]
    delays[0] = 0.0
    if delays[-1] > budget:
        delays[-1] = budget
    return delays


def estimate_peak_velocity(
    travel_px: float,
    duration: float = DEFAULT_ENTER_SEC,
    spring_preset: Optional[str] = None,
    curve: Tuple[float, float, float, float] = EXPO_OUT,
) -> float:
    """Analytical peak speed (px/s) for a motion traveling `travel_px` under a spring or Bezier curve."""
    dist = abs(float(travel_px))
    dur = float(duration)
    if dist <= 1e-6:
        return 0.0

    if spring_preset and spring_preset in SPRING_PRESETS:
        w, z = _resolve_spring(spring_preset)
        # Analytical maximum of ds/dt occurs at the first zero of d2s/dt2:
        #   underdamped: t_peak = atan(sqrt(1 - z^2) / z) / (w * sqrt(1 - z^2))
        #   critically damped: t_peak = 1 / w
        #   overdamped: t_peak = ln(r2 / r1) / (r1 - r2)
        if abs(z - 1.0) < 1e-6:
            t_peak = 1.0 / w
        elif z < 1.0:
            root = math.sqrt(1.0 - z * z)
            t_peak = math.atan2(root, z) / (w * root)
        else:
            alpha = w * math.sqrt(z * z - 1.0)
            r1 = -z * w + alpha
            r2 = -z * w - alpha
            t_peak = math.log(r2 / r1) / (r1 - r2)
        _, v_unit = spring_eval(t_peak, preset=spring_preset)
        return dist * abs(v_unit)

    if dur <= 1e-6:
        return 0.0
    # Sample analytical Bezier derivative densely to find exact peak slope
    peak_slope = 0.0
    for k in range(1, 32):
        _, dy_du = cubic_bezier_with_derivative(k / 32.0, *curve)
        if abs(dy_du) > peak_slope:
            peak_slope = abs(dy_du)
    return dist * (peak_slope / dur)


def _fnv1a_unit(key: str) -> float:
    h = 2166136261
    for b in key.encode("utf-8"):
        h = ((h ^ b) * 16777619) & 0xFFFFFFFF
    return (h & 0xFFFF) / 65535.0


def plan_velocity_sfx(
    events: Iterable[Dict[str, Any]],
    min_speed: float = 450.0,
    cooldown_sec: float = 0.65,
    existing_times: Optional[Iterable[float]] = None,
) -> List[Dict[str, Any]]:
    """Plan subtle velocity-driven SFX triggers from analytical motion events.

    Each event dict supports:
      - `at` (or `time`/`t`): timestamp in seconds
      - `speed` (or `peak_speed`/`velocity`, or `vx`+`vy`, or `travel_px`+`duration`/`spring`)
      - `kind` (optional): e.g. `'whip'`, `'whipLeft'`, `'whipRight'`, `'slide'`, `'pop'`, `'enter'`, `'exit'`
      - `id` (optional): source identifier for deterministic pitch seed
      - `preset` (optional): explicit SFX preset override

    Emits subtle SFX triggers (`'whoosh_soft'` for high-speed moves, `'tick_muted'` for crisp pops)
    with `volumeDb` mapped strictly inside `[-24.0, -17.0]` dBFS, deterministic `±4%` pitch
    variance (`pitchRatio` in `[0.96, 1.04]`), and strict `cooldown_sec` spacing.
    """
    min_spd = max(0.0, float(min_speed))
    cooldown = max(0.0, float(cooldown_sec))

    candidates: List[Dict[str, Any]] = []
    for raw_idx, ev in enumerate(events or ()):
        if not isinstance(ev, dict):
            continue
        raw_t = ev.get("at", ev.get("time", ev.get("t")))
        if raw_t is None:
            continue
        at = float(raw_t)
        if not math.isfinite(at) or at < 0.0:
            continue

        speed_val = ev.get("speed", ev.get("peak_speed", ev.get("velocity")))
        if speed_val is not None:
            speed = abs(float(speed_val))
        elif ev.get("vx") is not None or ev.get("vy") is not None:
            speed = math.hypot(float(ev.get("vx", 0.0)), float(ev.get("vy", 0.0)))
        elif ev.get("travel_px") is not None:
            curve_name = str(ev.get("curve") or "")
            curve_pts = (
                DISNEY_CURVES[curve_name]["bezier"]
                if curve_name in DISNEY_CURVES
                else (EXPO_IN if str(ev.get("kind") or "").lower() == "exit" else EXPO_OUT)
            )
            speed = estimate_peak_velocity(
                float(ev["travel_px"]),
                duration=float(ev.get("duration", DEFAULT_ENTER_SEC)),
                spring_preset=ev.get("spring"),
                curve=curve_pts,
            )
        else:
            continue

        if not math.isfinite(speed) or speed < min_spd:
            continue

        kind = str(ev.get("kind") or ev.get("type") or ev.get("motion") or "").strip().lower()
        explicit_preset = ev.get("preset")
        if explicit_preset:
            preset = str(explicit_preset)
        elif kind in ("pop", "rubberpop", "tick", "click", "badge", "stat", "scale_pop"):
            preset = "tick_muted"
        elif kind in ("whip", "whipleft", "whipright", "transition", "slide", "swipe", "move", "lightleak", "rackfocus"):
            preset = "whoosh_soft"
        else:
            # High-speed moves get airy soft whoosh; crisp mid-speed hits get muted tactile tick
            whoosh_threshold = max(min_spd * 1.6, 850.0)
            preset = "whoosh_soft" if speed >= whoosh_threshold else "tick_muted"

        candidates.append(
            {
                "at": at,
                "speed": speed,
                "preset": preset,
                "kind": kind or "motion",
                "source_id": str(ev.get("id") or f"ev{raw_idx}"),
                "raw_idx": raw_idx,
            }
        )

    # Process chronologically; break ties in favor of higher-velocity motion
    candidates.sort(key=lambda item: (item["at"], -item["speed"], item["raw_idx"]))

    occupied_times: List[float] = []
    if existing_times is not None:
        for et in existing_times:
            try:
                val = float(et)
                if math.isfinite(val):
                    occupied_times.append(val)
            except (TypeError, ValueError):
                pass

    speed_hi = max(min_spd * 4.5, 2200.0)
    planned: List[Dict[str, Any]] = []

    for c in candidates:
        at = c["at"]
        if cooldown > 0.0 and any(abs(at - prev) < (cooldown - 1e-9) for prev in occupied_times):
            continue

        norm = clamp((c["speed"] - min_spd) / max(1.0, speed_hi - min_spd), 0.0, 1.0)
        volume_db = round(-24.0 + 7.0 * norm, 2)
        volume_db = clamp(volume_db, -24.0, -17.0)

        # Deterministic +/-4% pitch variance
        seed_key = f"{c['source_id']}|{c['preset']}|{round(at, 4)}|{len(planned)}"
        u_hash = _fnv1a_unit(seed_key)
        pitch_var = round((2.0 * u_hash - 1.0) * 0.04, 5)
        pitch_ratio = round(1.0 + pitch_var, 5)

        occupied_times.append(at)
        planned.append(
            {
                "id": f"vel_sfx_{len(planned)}_{c['source_id']}",
                "preset": c["preset"],
                "at": round(at, 4),
                "volumeDb": volume_db,
                "pitchRatio": pitch_ratio,
                "pitchVariance": pitch_var,
                "pitchJitter": 0.04,
                "speed": round(c["speed"], 2),
                "kind": c["kind"],
                "auto": True,
            }
        )

    return planned


def _resolve_depth_plane(plane: Union[str, float, int]) -> float:
    if isinstance(plane, (int, float)) and not isinstance(plane, bool):
        val = float(plane)
        if not math.isfinite(val):
            raise ValueError(f"Depth plane coordinate must be finite, got {plane!r}")
        return clamp(val, 0.0, 2.0)
    key = str(plane or "").strip().lower()
    if key in DEPTH_PLANE_POSITIONS:
        return DEPTH_PLANE_POSITIONS[key]
    raise ValueError(
        f"Unknown depth plane {plane!r}; expected one of {tuple(DEPTH_PLANE_POSITIONS)} or float in [0, 2]"
    )


def depth_blur_sigma(
    z_plane: Union[str, float, int],
    focus_plane: Union[str, float, int],
    max_sigma: float = 10.0,
) -> float:
    """Compute Gaussian defocus blur sigma for smooth rack-focus across depth planes.

    Planes map monotonically along the optical axis:
      `behind_subject` (0.0) <-> `subject` (1.0) <-> `foreground` (2.0).

    Returns `0.0` when `z_plane` is in focus, `max_sigma * 0.5` for a 1-plane
    separation, and `max_sigma` for full 2-plane separation (`behind_subject`
    vs `foreground`), with smooth continuous interpolation for intermediate
    floating-point `focus_plane` values during rack-focus transitions.
    """
    ms = max(0.0, float(max_sigma))
    if ms <= 1e-9:
        return 0.0
    z_pos = _resolve_depth_plane(z_plane)
    f_pos = _resolve_depth_plane(focus_plane)
    dist = abs(z_pos - f_pos)
    return round(ms * clamp(dist / 2.0, 0.0, 1.0), 4)


def interpolate_focus_plane(
    from_plane: Union[str, float, int],
    to_plane: Union[str, float, int],
    u: float,
) -> float:
    """Smooth S-curve (`InOutQuart`) focus pull position between two depth planes."""
    p0 = _resolve_depth_plane(from_plane)
    p1 = _resolve_depth_plane(to_plane)
    if u <= 0.0:
        return p0
    if u >= 1.0:
        return p1
    eased = cubic_bezier(u, *IN_OUT_QUART)
    return p0 + (p1 - p0) * eased


# ---------------------------------------------------------------------------
# Measured Motion-Craft Easing Library & Anti-Zero-Scale Guards (v0.25.0)
# ---------------------------------------------------------------------------

NO_ZERO_SCALE_MIN: float = 0.40
NO_ZERO_SCALE_OVERSIZE: float = 1.40
MAX_SUBTLE_OVERSHOOT_RATIO: float = 0.09

# Curated 12-curve precision motion grammar covering entrances, exits,
# camera glides, linear drift, symmetric ramps, and bounded spring overshoots.
MEASURED_EASES: Dict[str, Dict[str, Any]] = {
    "soft_land": {
        "kind": "bezier",
        "bezier": (0.22, 0.78, 0.50, 0.95),
        "default_duration": 0.40,
        "category": "enter",
        "description": "Firm, calm deceleration for headline rises, UI cards, panels, and scale-ins.",
    },
    "snap_settle": {
        "kind": "bezier",
        "bezier": (0.14, 0.98, 0.28, 0.99),
        "default_duration": 0.36,
        "category": "enter",
        "description": "Front-loaded hero & CTA arrival (>50% travel early) with a long crisp settling tail.",
    },
    "whip_in": {
        "kind": "bezier",
        "bezier": (0.36, 0.95, 0.70, 1.00),
        "default_duration": 0.24,
        "category": "enter",
        "description": "Fast high-energy decelerating whip entry for large slides and camera sweeps.",
    },
    "camera_glide": {
        "kind": "bezier",
        "bezier": (0.12, 0.22, 0.52, 0.97),
        "default_duration": 0.34,
        "category": "move",
        "description": "Gentle ease-out glide for camera pushes, pointer travel, and medium UI moves.",
    },
    "linear_cruise": {
        "kind": "bezier",
        "bezier": (0.00, 0.00, 1.00, 1.00),
        "default_duration": 0.30,
        "category": "ambient",
        "description": "Constant-velocity progression for opacity fades, ambient drift, and background parallax.",
    },
    "soft_in_out": {
        "kind": "bezier",
        "bezier": (0.35, 0.08, 0.65, 0.92),
        "default_duration": 0.30,
        "category": "move",
        "description": "Symmetric low-tension S-curve for blur, color, and opacity ramps or gentle repositions.",
    },
    "gentle_in": {
        "kind": "bezier",
        "bezier": (0.28, 0.00, 0.62, 0.18),
        "default_duration": 0.30,
        "category": "exit",
        "description": "Mild accelerating departure for blur-out starts, fades, and slow pushes into a cut.",
    },
    "whip_exit": {
        "kind": "bezier",
        "bezier": (0.30, 0.00, 0.64, 0.05),
        "default_duration": 0.22,
        "category": "exit",
        "description": "Primary leaving curve for off-frame throws, scale exits, and departing whips.",
    },
    "crash_out": {
        "kind": "bezier",
        "bezier": (0.48, 0.00, 0.78, 0.02),
        "default_duration": 0.32,
        "category": "exit",
        "description": "Steep accelerating camera pull-off and punchy exit directly into a hard cut.",
    },
    "subtle_overshoot": {
        "kind": "spring",
        "omega": 5.15,
        "zeta": 0.52,
        "duration_scale": 1.0,
        "bezier": (0.295, 0.157, 0.309, 1.398),
        "default_duration": 0.48,
        "category": "overshoot",
        "description": "Subtle <=9% (~8.2%) late-peaking damped-spring overshoot for hero reveals and releases.",
    },
    "micro_pop": {
        "kind": "spring",
        "omega": 11.5,
        "zeta": 0.72,
        "duration_scale": 0.85,
        "bezier": (0.22, 0.65, 0.36, 1.12),
        "default_duration": 0.28,
        "category": "overshoot",
        "description": "Crisp <=5% (~4.0%) tactile spring micro-pop for checkmarks, badges, pills, and icons.",
    },
    "impact_slam": {
        "kind": "bezier",
        "bezier": (0.14, 1.75, 0.24, 0.99),
        "default_duration": 0.34,
        "category": "overshoot",
        "description": "High-energy early slam (~15.6% peak) relaxing cleanly to 1.0; reserve for hero payoffs.",
    },
}

MEASURED_EASE_ALIASES: Dict[str, str] = {
    "softland": "soft_land",
    "soft_landing": "soft_land",
    "snapsettle": "snap_settle",
    "crisp_snap_settle": "snap_settle",
    "whip": "whip_in",
    "whipin": "whip_in",
    "glide": "camera_glide",
    "cameraglide": "camera_glide",
    "smooth_glide": "camera_glide",
    "cruise": "linear_cruise",
    "linearcruise": "linear_cruise",
    "linear": "linear_cruise",
    "softinout": "soft_in_out",
    "gentlein": "gentle_in",
    "accelexit": "whip_exit",
    "accel_exit": "whip_exit",
    "whipexit": "whip_exit",
    "whipout": "whip_exit",
    "whip_out": "whip_exit",
    "crashout": "crash_out",
    "popover": "subtle_overshoot",
    "pop_over": "subtle_overshoot",
    "subtleovershoot": "subtle_overshoot",
    "late_overshoot": "subtle_overshoot",
    "micropop": "micro_pop",
    "tactile_pop": "micro_pop",
    "crashin": "impact_slam",
    "crash_in": "impact_slam",
    "bouncehard": "impact_slam",
    "bounce_hard": "impact_slam",
    "impactslam": "impact_slam",
}


def resolve_measured_ease_name(name: str) -> str:
    """Resolve a canonical `MEASURED_EASES` key or common alias (case/delimiter-insensitive)."""
    raw = str(name or "").strip()
    if raw in MEASURED_EASES:
        return raw
    norm_under = raw.lower().replace("-", "_").replace(" ", "_")
    if norm_under in MEASURED_EASES:
        return norm_under
    if norm_under in MEASURED_EASE_ALIASES:
        return MEASURED_EASE_ALIASES[norm_under]
    compact = norm_under.replace("_", "")
    if compact in MEASURED_EASE_ALIASES:
        return MEASURED_EASE_ALIASES[compact]
    raise ValueError(
        f"Unknown measured ease {name!r}; expected one of {tuple(MEASURED_EASES)}"
    )


def eval_measured_ease_with_derivative(name: str, t: float) -> Tuple[float, float]:
    """Evaluate a named curve in `MEASURED_EASES` at normalized `t in [0, 1]`.

    Returns `(value, dvalue_dt)` with exact endpoint continuity `f(0)=0.0`, `f(1)=1.0`.
    """
    canonical = resolve_measured_ease_name(name)
    u = float(t)
    if not math.isfinite(u):
        raise ValueError(f"Ease parameter t must be finite, got {t!r}")
    if u <= 0.0:
        return 0.0, 0.0
    if u >= 1.0:
        return 1.0, 0.0

    spec = MEASURED_EASES[canonical]
    if spec["kind"] == "spring":
        omega = float(spec["omega"])
        zeta = float(spec["zeta"])
        dur_scale = float(spec.get("duration_scale", 1.0))
        end_val, _ = spring_eval(dur_scale, omega=omega, zeta=zeta)
        val, vel = spring_eval(u * dur_scale, omega=omega, zeta=zeta)
        norm = end_val if abs(end_val) > 1e-9 else 1.0
        return val / norm, (vel * dur_scale) / norm

    bezier = spec["bezier"]
    return cubic_bezier_with_derivative(u, *bezier)


def eval_measured_ease(name: str, t: float) -> float:
    """Evaluate a named curve from `MEASURED_EASES` at normalized time `t in [0, 1]`.

    Deterministic and seek-safe: `eval_measured_ease(name, 0.0) == 0.0` and
    `eval_measured_ease(name, 1.0) == 1.0` for all 12 curated curves.
    """
    return eval_measured_ease_with_derivative(name, t)[0]


def overshoot_ratio(name: str, samples: int = 400) -> float:
    """Return peak fractional overshoot above `1.0` for a curve in `MEASURED_EASES`.

    Monotonic curves return `0.0`; overshooting curves return `max_t f(t) - 1.0`
    (e.g., `~0.082` for `'subtle_overshoot'`, strictly `<= 0.09`).
    """
    canonical = resolve_measured_ease_name(name)
    n = max(32, int(samples))
    best_i = n
    best_val = 1.0
    for i in range(1, n):
        val = eval_measured_ease(canonical, i / float(n))
        if val > best_val:
            best_val = val
            best_i = i

    if best_val <= 1.0 + 1e-6:
        return 0.0

    # Golden-section refinement on the bracket around best_i for <1e-6 peak precision
    a = max(0.0, (best_i - 1) / float(n))
    b = min(1.0, (best_i + 1) / float(n))
    inv_phi = (math.sqrt(5.0) - 1.0) / 2.0
    c = b - inv_phi * (b - a)
    d = a + inv_phi * (b - a)
    fc = eval_measured_ease(canonical, c)
    fd = eval_measured_ease(canonical, d)
    for _ in range(28):
        if fc > fd:
            b, d, fd = d, c, fc
            c = b - inv_phi * (b - a)
            fc = eval_measured_ease(canonical, c)
        else:
            a, c, fc = c, d, fd
            d = a + inv_phi * (b - a)
            fd = eval_measured_ease(canonical, d)
    peak = max(best_val, fc, fd, eval_measured_ease(canonical, 0.5 * (a + b)))
    ratio = max(0.0, peak - 1.0)
    return 0.0 if ratio <= 1e-6 else round(ratio, 6)


def enforce_no_zero_scale(
    start_scale: float,
    min_scale: float = NO_ZERO_SCALE_MIN,
    prefer_oversize: bool = False,
    oversize_scale: float = NO_ZERO_SCALE_OVERSIZE,
) -> float:
    """Guard entry scale factors against cheap `scale(0)` pop-ins.

    Enforces a non-zero starting scale (`>= min_scale`, default `0.40`) or an
    oversize identity arrival (`oversize_scale`, default `1.40`) when
    `prefer_oversize=True` and `start_scale` is zero, negative, non-finite,
    or below `min_scale`. Valid scales `>= min_scale` pass through unchanged.
    """
    floor = max(0.10, float(min_scale))
    over = max(1.05, float(oversize_scale))
    try:
        val = float(start_scale)
    except (TypeError, ValueError):
        return over if prefer_oversize else floor
    if not math.isfinite(val) or val < floor:
        return over if prefer_oversize else floor
    return val
