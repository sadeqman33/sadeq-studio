"""Fast local audio forensics engine for Sadeq Studio (Music, BPM, Beat-Sync, Loudness & SFX).

Analyzes any local audio/video file strictly read-only via a single FFmpeg 8.1 pipe pass
(zero temp audio files written next to source media!), measuring:
  - True EBU R128 loudness (`integrated_lufs`, `loudness_range_lu`, `true_peak_dbtp`, `mean_volume_db`)
  - 20 ms RMS energy envelope, music-bed detection & speech-vs-music profile
  - Bass-drop / energy-swell timestamps (sudden `<180 Hz` low-band jumps > +6 dB)
  - Tempo (`bpm`, `bpm_confidence`) via multi-band onset flux & autocorrelation `[65, 165]` BPM
    with octave-error verification, plus phase-locked `beat_times[]`
  - Audio-to-cut beat sync ratio (`±120 ms`) and `cut_sync_mode`
  - SFX transient spotter mapped to Sadeq Studio canonical SFX cues
    (`thump_soft`, `whoosh_soft`, `pop_subtle`, `tick_muted`, `riser_soft`)
  - Concise Arabic summary (`audio_summary_ar`)

Supports both NumPy (vectorized `rfft`) and a zero-dependency pure-stdlib `array`/`math.sumprod`
fallback running in `<1.5s` per 60s video.
"""

from __future__ import annotations

import argparse
import array
import json
import math
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Sequence

try:
    import numpy as np  # type: ignore
except ImportError:
    np = None  # type: ignore

try:
    import librosa as _librosa  # type: ignore
except ImportError:
    _librosa = None  # type: ignore


SAMPLE_RATE = 16000
HOP_SAMPLES = 320  # 20 ms hop -> 50 Hz analysis grid
WIN_SAMPLES = 800  # 50 ms window for low/mid spectral resolution
HALF_WIN = WIN_SAMPLES // 2  # 400 samples
FRAME_RATE = SAMPLE_RATE / HOP_SAMPLES  # 50.0 Hz
HOP_SEC = HOP_SAMPLES / SAMPLE_RATE  # 0.020 s
LIBROSA_HOP_SAMPLES = 160  # 10 ms hop -> 100 Hz high-precision librosa grid
LIBROSA_FRAME_RATE = SAMPLE_RATE / LIBROSA_HOP_SAMPLES  # 100.0 Hz
LIBROSA_HOP_SEC = LIBROSA_HOP_SAMPLES / SAMPLE_RATE  # 0.010 s

# Contiguous frequency bands covering 0..8000 Hz with zero blind spots.
BAND_EDGES_HZ = (
    (20.0, 180.0),    # b0: Sub / kick / bass drop / thump_soft
    (180.0, 450.0),   # b1: Low-mid / warm bass / voice fundamental
    (450.0, 1100.0),  # b2: Lower mid / speech body / whoosh core
    (1100.0, 2400.0), # b3: Upper mid / speech clarity / whoosh sweep
    (2400.0, 4200.0), # b4: Presence / upper whoosh / snappy pop
    (4200.0, 8000.0), # b5: High / crisp pop_subtle / tick_muted
)
BAND_CENTERS_HZ = (100.0, 285.0, 700.0, 1625.0, 3175.0, 5800.0)
BAND_FLUX_WEIGHTS = (1.45, 1.15, 1.0, 1.0, 1.1, 0.95)
VALID_SFX_CUES = ('thump_soft', 'whoosh_soft', 'pop_subtle', 'tick_muted', 'riser_soft')

_EBUR_I_RE = re.compile(r'Integrated loudness:\s*I:\s*([+-]?\d+(?:\.\d+)?)\s*LUFS', re.S)
_EBUR_LRA_RE = re.compile(r'Loudness range:\s*LRA:\s*([+-]?\d+(?:\.\d+)?)\s*LU', re.S)
_EBUR_TPK_RE = re.compile(r'True peak:\s*Peak:\s*([+-]?\d+(?:\.\d+)?)\s*dBFS', re.S)
_MEAN_VOL_RE = re.compile(r'mean_volume:\s*([+-]?\d+(?:\.\d+)?)\s*dB')

_NO_AUDIO_TOKENS = (
    'matches no streams',
    'does not contain any stream',
    'output file does not contain any stream',
    'stream specifier',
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


def is_available() -> bool:
    """Return True if local FFmpeg is available on PATH or SADEQ_FFMPEG."""
    try:
        _find_binary('ffmpeg', 'SADEQ_FFMPEG')
        return True
    except RuntimeError:
        return False


def has_librosa() -> bool:
    """Return True if optional high-precision librosa beat/onset tracker is importable."""
    return (_librosa is not None) and (np is not None)


def _probe_duration(media_path: Path) -> float:
    try:
        ffprobe = _find_binary('ffprobe', 'SADEQ_FFPROBE')
    except RuntimeError:
        return 0.0
    try:
        proc = subprocess.run(
            [
                ffprobe, '-v', 'error',
                '-show_entries', 'format=duration',
                '-of', 'default=noprint_wrappers=1:nokey=1',
                str(media_path),
            ],
            capture_output=True,
            text=True,
            timeout=15,
        )
        if proc.returncode == 0:
            val = float((proc.stdout or '').strip() or '0')
            if math.isfinite(val) and val > 0.0:
                return round(val, 3)
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return 0.0


def _parse_loudness_metrics(stderr_text: str) -> dict[str, float | None]:
    summary_idx = stderr_text.rfind('Summary:')
    summary = stderr_text[summary_idx:] if summary_idx >= 0 else stderr_text

    def _match_float(pattern: re.Pattern[str], text: str) -> float | None:
        m = pattern.search(text)
        if not m:
            return None
        try:
            v = float(m.group(1))
            return round(v, 2) if math.isfinite(v) else None
        except ValueError:
            return None

    return {
        'integrated_lufs': _match_float(_EBUR_I_RE, summary),
        'loudness_range_lu': _match_float(_EBUR_LRA_RE, summary),
        'true_peak_dbtp': _match_float(_EBUR_TPK_RE, summary),
        'mean_volume_db': _match_float(_MEAN_VOL_RE, stderr_text),
    }


def _amp_to_db(amp: float, floor_db: float = -96.0) -> float:
    if amp <= 1e-9:
        return floor_db
    val = 20.0 * math.log10(amp)
    return val if val > floor_db else floor_db


def _power_to_db(pwr: float, floor_db: float = -96.0) -> float:
    if pwr <= 1e-18:
        return floor_db
    val = 10.0 * math.log10(pwr)
    return val if val > floor_db else floor_db


def _percentile(sorted_vals: Sequence[float], q: float) -> float:
    n = len(sorted_vals)
    if n == 0:
        return 0.0
    if n == 1:
        return float(sorted_vals[0])
    pos = (n - 1) * min(max(q, 0.0), 1.0)
    lo = int(math.floor(pos))
    hi = min(n - 1, lo + 1)
    frac = pos - lo
    return float(sorted_vals[lo]) * (1.0 - frac) + float(sorted_vals[hi]) * frac


def _local_ring_median(values: Sequence[float], half_win: int = 25, exclude_half: int = 4, stride: int = 2) -> list[float]:
    """Fast local background median over `[i-half_win..i-exclude_half] U [i+exclude_half..i+half_win]`."""
    n = len(values)
    out = [0.0] * n
    if n == 0:
        return out
    for i in range(n):
        lo = max(0, i - half_win)
        hi = min(n, i + half_win + 1)
        ex_lo = max(0, i - exclude_half)
        ex_hi = min(n, i + exclude_half + 1)
        ring: list[float] = []
        if ex_lo > lo:
            ring.extend(values[lo:ex_lo:stride])
        if hi > ex_hi:
            ring.extend(values[ex_hi:hi:stride])
        if not ring:
            ring = list(values[lo:hi])
        ring.sort()
        out[i] = ring[len(ring) // 2]
    return out


def _extract_features_numpy(
    media_path: Path,
    ffmpeg: str,
    max_duration_sec: float | None,
) -> tuple[bool, dict[str, Any]]:
    assert np is not None
    cmd = [ffmpeg, '-hide_banner', '-nostdin', '-vn', '-i', str(media_path)]
    if max_duration_sec is not None and max_duration_sec > 0.0:
        cmd.extend(['-t', f'{max_duration_sec:g}'])
    cmd.extend([
        '-filter_complex',
        '[0:a:0]asplit=2[eb][pcm];[eb]ebur128=peak=true:framelog=quiet,volumedetect[enull]',
        '-map', '[enull]', '-f', 'null', '-',
        '-map', '[pcm]', '-ac', '1', '-ar', str(SAMPLE_RATE), '-f', 'f32le', 'pipe:1',
    ])
    proc = subprocess.run(cmd, capture_output=True, timeout=90)
    stderr_text = (proc.stderr or b'').decode('utf-8', errors='replace')
    if proc.returncode != 0:
        low_err = stderr_text.lower()
        if any(tok in low_err for tok in _NO_AUDIO_TOKENS):
            return False, {'stderr': stderr_text}
        raise RuntimeError(f'FFmpeg audio extraction failed on {media_path.name}: {stderr_text.strip()[-400:]}')

    raw = proc.stdout or b''
    usable = (len(raw) // 4) * 4
    if usable < 4:
        return False, {'stderr': stderr_text}

    samples = np.frombuffer(raw[:usable], dtype='<f4').astype(np.float64, copy=False)
    n_samples = int(samples.shape[0])
    duration_sec = n_samples / float(SAMPLE_RATE)
    loudness = _parse_loudness_metrics(stderr_text)
    overall_rms = float(np.sqrt(np.mean(samples * samples) + 1e-18))
    if loudness['mean_volume_db'] is None:
        loudness['mean_volume_db'] = round(_amp_to_db(overall_rms), 2)

    n_frames = max(1, (n_samples + HOP_SAMPLES - 1) // HOP_SAMPLES)
    padded = np.zeros(n_frames * HOP_SAMPLES + WIN_SAMPLES, dtype=np.float64)
    padded[HALF_WIN:HALF_WIN + n_samples] = samples

    # Vectorized frame view: shape (n_frames, WIN_SAMPLES), centered at t_i = i * 0.020s.
    stride = padded.strides[0]
    frames50 = np.lib.stride_tricks.as_strided(
        padded,
        shape=(n_frames, WIN_SAMPLES),
        strides=(HOP_SAMPLES * stride, stride),
    )
    frames20 = frames50[:, 240:560]

    rms_arr = np.sqrt(np.mean(frames20 * frames20, axis=1) + 1e-18)
    peak_arr = np.max(np.abs(frames20), axis=1)
    crest_arr = peak_arr / np.maximum(rms_arr, 1e-7)

    # 50 ms Hann FFT for bands 0..3 (sharp low-band resolution) and 20 ms Hann FFT for bands 4..5.
    hann50 = np.hanning(WIN_SAMPLES)
    norm50 = float(np.sum(hann50 * hann50))
    spec50 = np.abs(np.fft.rfft(frames50 * hann50, axis=1)) ** 2 / (norm50 * 0.5)
    freqs50 = np.fft.rfftfreq(WIN_SAMPLES, d=1.0 / SAMPLE_RATE)

    hann20 = np.hanning(HOP_SAMPLES)
    norm20 = float(np.sum(hann20 * hann20))
    spec20 = np.abs(np.fft.rfft(frames20 * hann20, axis=1)) ** 2 / (norm20 * 0.5)
    freqs20 = np.fft.rfftfreq(HOP_SAMPLES, d=1.0 / SAMPLE_RATE)

    band_e = np.zeros((n_frames, 6), dtype=np.float64)
    for b, (f_lo, f_hi) in enumerate(BAND_EDGES_HZ):
        if b < 4:
            mask = (freqs50 >= f_lo) & (freqs50 < f_hi)
            # Parseval-normalized band power matching time-domain mean-square power.
            band_e[:, b] = np.sum(spec50[:, mask], axis=1) / float(WIN_SAMPLES)
        else:
            mask = (freqs20 >= f_lo) & (freqs20 <= f_hi)
            band_e[:, b] = np.sum(spec20[:, mask], axis=1) / float(HOP_SAMPLES)

    total_spec = np.sum(spec50[:, 1:], axis=1) + 1e-18
    centroid_arr = np.sum(spec50[:, 1:] * freqs50[1:], axis=1) / total_spec

    return True, {
        'backend': 'numpy',
        'duration_sec': duration_sec,
        'loudness': loudness,
        'overall_rms': overall_rms,
        'n_frames': n_frames,
        'rms': rms_arr.tolist(),
        'peak': peak_arr.tolist(),
        'crest': crest_arr.tolist(),
        'band_energy': band_e.tolist(),
        'centroid_hz': centroid_arr.tolist(),
        'samples_f32': samples.astype(np.float32, copy=False),
    }


def _extract_features_stdlib(
    media_path: Path,
    ffmpeg: str,
    max_duration_sec: float | None,
) -> tuple[bool, dict[str, Any]]:
    filter_complex = (
        '[0:a:0]asplit=2[eb][pcm];'
        '[eb]ebur128=peak=true:framelog=quiet,volumedetect[enull];'
        f'[pcm]aresample={SAMPLE_RATE},aformat=channel_layouts=mono,asplit=7[raw][b0][b1][b2][b3][b4][b5];'
        '[b0]lowpass=f=180:poles=2[f0];'
        '[b1]highpass=f=180:poles=2,lowpass=f=450:poles=2[f1];'
        '[b2]highpass=f=450:poles=2,lowpass=f=1100:poles=2[f2];'
        '[b3]highpass=f=1100:poles=2,lowpass=f=2400:poles=2[f3];'
        '[b4]highpass=f=2400:poles=2,lowpass=f=4200:poles=2[f4];'
        '[b5]highpass=f=4200:poles=2[f5];'
        '[raw][f0][f1][f2][f3][f4][f5]amerge=inputs=7[out]'
    )
    cmd = [ffmpeg, '-hide_banner', '-nostdin', '-vn', '-i', str(media_path)]
    if max_duration_sec is not None and max_duration_sec > 0.0:
        cmd.extend(['-t', f'{max_duration_sec:g}'])
    cmd.extend([
        '-filter_complex', filter_complex,
        '-map', '[enull]', '-f', 'null', '-',
        '-map', '[out]', '-f', 'f32le', 'pipe:1',
    ])
    proc = subprocess.run(cmd, capture_output=True, timeout=90)
    stderr_text = (proc.stderr or b'').decode('utf-8', errors='replace')
    if proc.returncode != 0:
        low_err = stderr_text.lower()
        if any(tok in low_err for tok in _NO_AUDIO_TOKENS):
            return False, {'stderr': stderr_text}
        raise RuntimeError(f'FFmpeg audio extraction failed on {media_path.name}: {stderr_text.strip()[-400:]}')

    raw = proc.stdout or b''
    frame_bytes = 7 * 4
    usable = (len(raw) // frame_bytes) * frame_bytes
    if usable < frame_bytes:
        return False, {'stderr': stderr_text}

    arr = array.array('f')
    arr.frombytes(raw[:usable])
    if sys.byteorder != 'little':
        arr.byteswap()
    interleaved = arr.tolist()

    raw_ch = interleaved[0::7]
    n_samples = len(raw_ch)
    duration_sec = n_samples / float(SAMPLE_RATE)
    loudness = _parse_loudness_metrics(stderr_text)

    sumprod = math.sumprod
    overall_rms = math.sqrt(sumprod(raw_ch, raw_ch) / max(1, n_samples))
    if loudness['mean_volume_db'] is None:
        loudness['mean_volume_db'] = round(_amp_to_db(overall_rms), 2)

    n_frames = max(1, (n_samples + HOP_SAMPLES - 1) // HOP_SAMPLES)
    pad_len = n_frames * HOP_SAMPLES + WIN_SAMPLES
    tail_zeros = [0.0] * max(0, pad_len - HALF_WIN - n_samples)
    lead_zeros = [0.0] * HALF_WIN

    channels: list[list[float]] = [lead_zeros + raw_ch + tail_zeros]
    for c in range(1, 7):
        channels.append(lead_zeros + interleaved[c::7] + tail_zeros)

    ch_raw = channels[0]
    b0, b1, b2, b3, b4, b5 = channels[1], channels[2], channels[3], channels[4], channels[5], channels[6]

    rms: list[float] = [0.0] * n_frames
    peak: list[float] = [0.0] * n_frames
    crest: list[float] = [0.0] * n_frames
    band_energy: list[list[float]] = []
    centroid_hz: list[float] = [0.0] * n_frames

    inv_win = 1.0 / float(WIN_SAMPLES)
    inv_hop = 1.0 / float(HOP_SAMPLES)
    c0, c1, c2, c3, c4, c5 = BAND_CENTERS_HZ

    for i in range(n_frames):
        off = i * HOP_SAMPLES
        off20 = off + 240
        end20 = off20 + HOP_SAMPLES
        end50 = off + WIN_SAMPLES

        seg20 = ch_raw[off20:end20]
        r_val = math.sqrt(sumprod(seg20, seg20) * inv_hop)
        p_val = max(max(seg20), -min(seg20))
        rms[i] = r_val
        peak[i] = p_val
        crest[i] = p_val / max(r_val, 1e-7)

        s0 = b0[off:end50]
        s1 = b1[off:end50]
        s2 = b2[off:end50]
        s3 = b3[off:end50]
        s4 = b4[off20:end20]
        s5 = b5[off20:end20]

        e0 = sumprod(s0, s0) * inv_win
        e1 = sumprod(s1, s1) * inv_win
        e2 = sumprod(s2, s2) * inv_win
        e3 = sumprod(s3, s3) * inv_win
        e4 = sumprod(s4, s4) * inv_hop
        e5 = sumprod(s5, s5) * inv_hop

        band_energy.append([e0, e1, e2, e3, e4, e5])
        tot = e0 + e1 + e2 + e3 + e4 + e5
        if tot > 1e-14:
            centroid_hz[i] = (c0 * e0 + c1 * e1 + c2 * e2 + c3 * e3 + c4 * e4 + c5 * e5) / tot
        else:
            centroid_hz[i] = 0.0

    return True, {
        'backend': 'stdlib',
        'duration_sec': duration_sec,
        'loudness': loudness,
        'overall_rms': overall_rms,
        'n_frames': n_frames,
        'rms': rms,
        'peak': peak,
        'crest': crest,
        'band_energy': band_energy,
        'centroid_hz': centroid_hz,
    }


def _compute_onset_envelope(band_energy: list[list[float]]) -> list[float]:
    """Positive half-wave rectified log-compressed multi-band spectral flux minus local mean."""
    n = len(band_energy)
    if n < 2:
        return [0.0] * n

    log_b = [
        [math.log1p(1000.0 * e) for e in row]
        for row in band_energy
    ]
    w0, w1, w2, w3, w4, w5 = BAND_FLUX_WEIGHTS
    raw_flux = [0.0] * n
    for i in range(1, n):
        cur = log_b[i]
        prev = log_b[i - 1]
        d0 = cur[0] - prev[0]
        d1 = cur[1] - prev[1]
        d2 = cur[2] - prev[2]
        d3 = cur[3] - prev[3]
        d4 = cur[4] - prev[4]
        d5 = cur[5] - prev[5]
        raw_flux[i] = (
            (w0 * d0 if d0 > 0.0 else 0.0)
            + (w1 * d1 if d1 > 0.0 else 0.0)
            + (w2 * d2 if d2 > 0.0 else 0.0)
            + (w3 * d3 if d3 > 0.0 else 0.0)
            + (w4 * d4 if d4 > 0.0 else 0.0)
            + (w5 * d5 if d5 > 0.0 else 0.0)
        )

    # Prefix-sum O(n) local moving average over +-10 frames (+-200 ms) for zero-drift onset function.
    prefix = [0.0] * (n + 1)
    acc = 0.0
    for i, v in enumerate(raw_flux):
        acc += v
        prefix[i + 1] = acc

    odf = [0.0] * n
    hw = 10
    for i in range(n):
        lo = max(0, i - hw)
        hi = min(n, i + hw + 1)
        loc_mean = (prefix[hi] - prefix[lo]) / float(hi - lo)
        val = raw_flux[i] - loc_mean
        odf[i] = val if val > 0.0 else 0.0
    return odf


def _estimate_tempo_and_beats(
    odf: list[float],
    duration_sec: float,
) -> tuple[float | None, float, list[float], list[float]]:
    """Estimate BPM in [65, 165] via onset autocorrelation + octave-error check, plus beat grid."""
    n = len(odf)
    if n < 50 or duration_sec < 1.0:
        return None, 0.0, [], []

    sumprod = math.sumprod
    energy0 = sumprod(odf, odf)
    if energy0 <= 1e-10:
        return None, 0.0, [], []

    # Strong standalone onset peaks (used for cut-sync fallback and phase confirmation).
    mean_o = sum(odf) / n
    var_o = sum((v - mean_o) ** 2 for v in odf) / n
    std_o = math.sqrt(var_o)
    onset_thresh = mean_o + 1.45 * std_o
    strong_onsets: list[float] = []
    min_sep_frames = 7  # 140 ms
    last_pk = -min_sep_frames
    for i in range(1, n - 1):
        v = odf[i]
        if v >= onset_thresh and v >= odf[i - 1] and v >= odf[i + 1]:
            if i - last_pk >= min_sep_frames:
                strong_onsets.append(round(i * HOP_SEC, 3))
                last_pk = i
            elif strong_onsets and v > odf[last_pk]:
                strong_onsets[-1] = round(i * HOP_SEC, 3)
                last_pk = i

    # Lag bounds for [65, 165] BPM at 50 Hz: L = 3000 / BPM -> [18, 46].
    min_lag = 18  # 166.7 BPM
    max_lag = 46  # 65.2 BPM
    max_eval_lag = min(n - 10, max_lag * 3 + 2)
    if max_eval_lag <= min_lag + 2:
        return None, 0.0, [], strong_onsets

    # Gentle [0.25, 0.5, 0.25] smoothing before autocorrelation prevents fractional-frame
    # lag attenuation (e.g., 140 BPM = 21.43 frames) without blurring separate beats.
    odf_s = [0.0] * n
    odf_s[0] = 0.75 * odf[0] + 0.25 * odf[1]
    for i in range(1, n - 1):
        odf_s[i] = 0.25 * odf[i - 1] + 0.50 * odf[i] + 0.25 * odf[i + 1]
    odf_s[n - 1] = 0.25 * odf[n - 2] + 0.75 * odf[n - 1]

    ac = [0.0] * (max_eval_lag + 1)
    for lag in range(1, max_eval_lag + 1):
        ov = n - lag
        if ov < 12:
            break
        raw_corr = sumprod(odf_s[:ov], odf_s[lag:])
        # Overlap-compensated normalized autocorrelation with mild long-lag taper.
        denom = math.sqrt(
            (sumprod(odf_s[:ov], odf_s[:ov]) + 1e-12) * (sumprod(odf_s[lag:], odf_s[lag:]) + 1e-12)
        )
        taper = min(1.0, ov / max(1.0, 0.45 * n))
        ac[lag] = max(0.0, (raw_corr / denom) * taper)

    # Multi-harmonic comb score with gentle perceptual tempo prior around 115 BPM.
    valid_max_lag = min(max_lag, max_eval_lag - 1)
    scores: dict[int, float] = {}
    for lag in range(min_lag, valid_max_lag + 1):
        bpm_cand = (60.0 * FRAME_RATE) / float(lag)
        if not (64.5 <= bpm_cand <= 166.7):
            continue
        c1 = ac[lag]
        c2 = ac[lag * 2] if lag * 2 <= max_eval_lag else c1 * 0.65
        c3 = ac[lag * 3] if lag * 3 <= max_eval_lag else c2 * 0.65
        comb = c1 + 0.45 * c2 + 0.20 * c3
        prior = math.exp(-0.5 * (math.log(bpm_cand / 115.0) / 0.55) ** 2)
        scores[lag] = comb * (0.88 + 0.12 * prior)

    if not scores:
        return None, 0.0, [], strong_onsets

    best_lag = max(scores.items(), key=lambda kv: kv[1])[0]

    # Octave-error check (both half-time and double-time verification).
    half_exact = best_lag / 2.0
    half_candidates = [
        lag for lag in (int(math.floor(half_exact)), int(math.ceil(half_exact)))
        if min_lag <= lag <= valid_max_lag
    ]
    if half_candidates:
        best_half = max(half_candidates, key=lambda l: ac[l])
        if ac[best_half] >= 0.65 * ac[best_lag]:
            best_lag = best_half

    dbl_lag = best_lag * 2
    best_bpm_prelim = (60.0 * FRAME_RATE) / float(best_lag)
    if best_bpm_prelim > 142.0 and min_lag <= dbl_lag <= valid_max_lag:
        if ac[dbl_lag] > 1.25 * ac[best_lag]:
            best_lag = dbl_lag

    # Sub-frame parabolic interpolation around best_lag for crisp BPM precision.
    refined_lag = float(best_lag)
    if best_lag > 1 and best_lag + 1 <= max_eval_lag:
        y_m, y_0, y_p = ac[best_lag - 1], ac[best_lag], ac[best_lag + 1]
        denom_p = y_m - 2.0 * y_0 + y_p
        if abs(denom_p) > 1e-9 and y_0 >= y_m and y_0 >= y_p:
            delta = 0.5 * (y_m - y_p) / denom_p
            refined_lag = best_lag + min(max(delta, -0.5), 0.5)

    bpm = round(min(max((60.0 * FRAME_RATE) / refined_lag, 65.0), 165.0), 1)

    in_range_ac = sorted(ac[lag] for lag in range(min_lag, valid_max_lag + 1))
    med_ac = _percentile(in_range_ac, 0.50)
    peak_ac = ac[best_lag]
    contrast = max(0.0, (peak_ac - med_ac) / max(1.0 - med_ac, 1e-6))
    bpm_confidence = round(min(max(0.62 * peak_ac + 0.38 * contrast, 0.0), 1.0), 3)

    if bpm_confidence < 0.14:
        return bpm, bpm_confidence, [], strong_onsets

    # Phase-locked beat grid estimation with local +-60 ms onset snapping.
    period_frames = (60.0 * FRAME_RATE) / bpm
    phase_steps = max(1, int(round(period_frames)))
    best_phase = 0
    best_phase_score = -1.0
    for phase in range(phase_steps):
        total = 0.0
        k = 0
        while True:
            pos = int(round(phase + k * period_frames))
            if pos >= n:
                break
            lo = max(0, pos - 1)
            hi = min(n, pos + 2)
            total += max(odf[lo:hi])
            k += 1
        if total > best_phase_score:
            best_phase_score = total
            best_phase = phase

    # Collect raw grid positions and snap to strong local onset peaks within +-60 ms (+-3 frames).
    raw_beats: list[int] = []
    raw_strengths: list[float] = []
    k = 0
    while True:
        pos = int(round(best_phase + k * period_frames))
        if pos >= n:
            break
        lo = max(0, pos - 3)
        hi = min(n, pos + 4)
        local_idx = max(range(lo, hi), key=lambda idx: odf[idx])
        raw_beats.append(pos)
        raw_strengths.append(odf[local_idx])
        k += 1

    mean_beat_str = (sum(raw_strengths) / len(raw_strengths)) if raw_strengths else 0.0
    beat_times: list[float] = []
    for pos in raw_beats:
        lo = max(0, pos - 3)
        hi = min(n, pos + 4)
        local_idx = max(range(lo, hi), key=lambda idx: odf[idx])
        chosen = local_idx if odf[local_idx] >= 0.40 * mean_beat_str else pos
        t_val = round(min(max(chosen * HOP_SEC, 0.0), duration_sec), 3)
        if not beat_times or (t_val - beat_times[-1]) >= 0.18:
            beat_times.append(t_val)

    return bpm, bpm_confidence, beat_times, strong_onsets


def _estimate_tempo_and_beats_librosa(
    samples_f32: Any,
    duration_sec: float,
) -> tuple[float | None, float, list[float], list[float], list[float]]:
    """High-precision Mel-flux beat & onset tracker powered by optional `librosa`.

    Operates strictly on in-memory decoded PCM (`samples_f32`, 16 kHz mono) so source
    media stays strictly read-only with zero extra FFmpeg passes. Includes octave-error
    verification across `[65, 165]` BPM and rhythmic periodicity confidence scoring.
    """
    assert _librosa is not None and np is not None
    if duration_sec < 1.0 or int(samples_f32.shape[0]) < SAMPLE_RATE:
        return None, 0.0, [], [], []

    hop = LIBROSA_HOP_SAMPLES
    fps_o = LIBROSA_FRAME_RATE  # 100.0 Hz
    hop_sec = LIBROSA_HOP_SEC  # 0.010 s

    oenv = _librosa.onset.onset_strength(y=samples_f32, sr=SAMPLE_RATE, hop_length=hop)
    oenv = np.asarray(oenv, dtype=np.float64)
    n = int(oenv.shape[0])
    if n < 80:
        return None, 0.0, [], [], []

    # Guard pure steady tones / silence (ignore first 2 edge frames)
    body = oenv[2:]
    mean_o = float(np.mean(body))
    std_o = float(np.std(body))
    if std_o < 0.05 or float(np.max(body)) < 0.20:
        return None, 0.0, [], [], []

    # High-precision onset detection with backtracking to true transient attack
    onset_frames = _librosa.onset.onset_detect(
        onset_envelope=oenv,
        sr=SAMPLE_RATE,
        hop_length=hop,
        backtrack=True,
    )
    all_onset_times: list[float] = []
    for fr in np.asarray(onset_frames).reshape(-1):
        t_val = round(min(max(float(fr) * hop_sec, 0.0), duration_sec), 3)
        if not all_onset_times or (t_val - all_onset_times[-1]) >= 0.04:
            all_onset_times.append(t_val)

    # Statistically strong onsets (min 140 ms separation) for clean cut-sync fallback
    onset_thresh = mean_o + 1.45 * std_o
    strong_onsets: list[float] = []
    min_sep = max(1, int(round(0.140 * fps_o)))
    last_pk = -min_sep
    for i in range(1, n - 1):
        v = float(oenv[i])
        if v >= onset_thresh and v >= float(oenv[i - 1]) and v >= float(oenv[i + 1]):
            if i - last_pk >= min_sep:
                strong_onsets.append(round(min(max(i * hop_sec, 0.0), duration_sec), 3))
                last_pk = i
            elif strong_onsets and v > float(oenv[last_pk]):
                strong_onsets[-1] = round(min(max(i * hop_sec, 0.0), duration_sec), 3)
                last_pk = i

    # Fast FFT normalized autocorrelation on lightly smoothed onset envelope for octave & confidence check
    kernel = np.array([0.25, 0.50, 0.25], dtype=np.float64)
    oenv_s = np.convolve(oenv, kernel, mode='same')
    min_lag = int(round((60.0 * fps_o) / 166.7))  # 36 frames
    max_lag = int(round((60.0 * fps_o) / 64.5))   # 93 frames
    max_eval_lag = min(n - 12, max_lag * 2 + 4)
    if max_eval_lag <= min_lag + 2:
        return None, 0.0, [], strong_onsets, all_onset_times

    ac = np.zeros(max_eval_lag + 1, dtype=np.float64)
    for lag in range(1, max_eval_lag + 1):
        ov = n - lag
        if ov < 24:
            break
        a_seg = oenv_s[:ov]
        b_seg = oenv_s[lag:]
        denom = math.sqrt(float(np.dot(a_seg, a_seg) + 1e-12) * float(np.dot(b_seg, b_seg) + 1e-12))
        taper = min(1.0, ov / max(1.0, 0.45 * n))
        ac[lag] = max(0.0, (float(np.dot(a_seg, b_seg)) / denom) * taper)

    # Primary librosa dynamic-programming beat tracker
    tempo_raw, beats_raw = _librosa.beat.beat_track(
        onset_envelope=oenv,
        sr=SAMPLE_RATE,
        hop_length=hop,
        units='time',
        trim=False,
    )
    tempo_arr = np.asarray(tempo_raw, dtype=np.float64).reshape(-1)
    tempo = float(tempo_arr[0]) if tempo_arr.size > 0 and math.isfinite(float(tempo_arr[0])) else 0.0
    if tempo <= 0.0:
        return None, 0.0, [], strong_onsets, all_onset_times

    # Fold tempo cleanly into [65, 165] BPM and verify against half/double octave traps
    octave_changed = False
    while tempo < 65.0 and tempo * 2.0 <= 165.0:
        tempo *= 2.0
        octave_changed = True
    while tempo > 165.0 and tempo * 0.5 >= 65.0:
        tempo *= 0.5
        octave_changed = True

    est_lag = int(round((60.0 * fps_o) / max(tempo, 1.0)))
    est_lag = min(max(est_lag, min_lag), min(max_lag, max_eval_lag - 1))

    # Check if double-time mistakenly picked twice true tempo (every other beat weak, 2x lag stronger)
    dbl_lag = est_lag * 2
    if tempo > 130.0 and min_lag <= dbl_lag <= min(max_lag, max_eval_lag - 1):
        if float(ac[dbl_lag]) > 1.20 * float(ac[est_lag]):
            tempo *= 0.5
            est_lag = dbl_lag
            octave_changed = True

    # Check if half-time mistakenly picked half true tempo
    half_lag = int(round(est_lag / 2.0))
    if tempo < 85.0 and min_lag <= half_lag <= min(max_lag, max_eval_lag - 1):
        if float(ac[half_lag]) >= 0.85 * float(ac[est_lag]):
            tempo *= 2.0
            est_lag = half_lag
            octave_changed = True

    if octave_changed:
        tempo_raw2, beats_raw = _librosa.beat.beat_track(
            onset_envelope=oenv,
            sr=SAMPLE_RATE,
            hop_length=hop,
            start_bpm=tempo,
            tightness=180.0,
            units='time',
            trim=False,
        )
        t2_arr = np.asarray(tempo_raw2, dtype=np.float64).reshape(-1)
        if t2_arr.size > 0 and math.isfinite(float(t2_arr[0])) and 64.5 <= float(t2_arr[0]) <= 166.7:
            tempo = float(t2_arr[0])

    # Local sub-frame parabolic refinement on autocorrelation around librosa's tempo lag
    search_lo = max(min_lag, est_lag - 2)
    search_hi = min(min(max_lag, max_eval_lag - 1), est_lag + 2)
    best_lag = max(range(search_lo, search_hi + 1), key=lambda l: float(ac[l]))
    refined_lag = float(best_lag)
    if 1 < best_lag < max_eval_lag:
        y_m, y_0, y_p = float(ac[best_lag - 1]), float(ac[best_lag]), float(ac[best_lag + 1])
        denom_p = y_m - 2.0 * y_0 + y_p
        if abs(denom_p) > 1e-9 and y_0 >= y_m and y_0 >= y_p:
            delta = 0.5 * (y_m - y_p) / denom_p
            refined_lag = best_lag + min(max(delta, -0.5), 0.5)
    refined_bpm = (60.0 * fps_o) / refined_lag
    # Prefer parabolic-refined BPM when consistent with librosa's tracked tempo (eliminates hop quantization)
    if abs(refined_bpm - tempo) <= max(3.5, tempo * 0.04):
        bpm = round(min(max(refined_bpm, 65.0), 165.0), 1)
    else:
        bpm = round(min(max(tempo, 65.0), 165.0), 1)

    valid_max_lag = min(max_lag, max_eval_lag - 1)
    in_range_ac = sorted(float(ac[l]) for l in range(min_lag, valid_max_lag + 1))
    med_ac = _percentile(in_range_ac, 0.50)
    peak_ac = float(ac[best_lag])
    contrast = max(0.0, (peak_ac - med_ac) / max(1.0 - med_ac, 1e-6))
    bpm_confidence = round(min(max(0.62 * peak_ac + 0.38 * contrast, 0.0), 1.0), 3)

    if bpm_confidence < 0.14:
        return bpm, bpm_confidence, [], strong_onsets, all_onset_times

    beat_times: list[float] = []
    for bt in np.asarray(beats_raw, dtype=np.float64).reshape(-1):
        t_val = round(min(max(float(bt), 0.0), duration_sec), 3)
        if not beat_times or (t_val - beat_times[-1]) >= 0.18:
            beat_times.append(t_val)

    return bpm, bpm_confidence, beat_times, strong_onsets, all_onset_times


def _detect_bass_drops(
    band_energy: list[list[float]],
    duration_sec: float,
) -> list[dict[str, Any]]:
    """Detect sudden low-band (<180 Hz) energy jumps > +6 dB over preceding baseline."""
    n = len(band_energy)
    if n < 35:
        return []

    low_e = [row[0] for row in band_energy]
    low_db_sorted = sorted(_power_to_db(e) for e in low_e)
    global_low_p90 = _percentile(low_db_sorted, 0.90)
    if global_low_p90 < -45.0:
        return []

    # Prefix sums for O(n) pre/post low-band window averages:
    # pre-window: [i-40, i-2) = 760 ms (averages across regular periodic kicks)
    # post-window: [i, i+12) = 240 ms (sustained sub-bass drop energy)
    prefix = [0.0] * (n + 1)
    acc = 0.0
    for i, e in enumerate(low_e):
        acc += e
        prefix[i + 1] = acc

    min_post_db = max(-36.0, global_low_p90 - 12.0)
    pre_floor = 10.0 ** (-55.0 / 10.0)
    jumps: list[tuple[int, float, float]] = []

    start_idx = max(25, int(round(0.50 / HOP_SEC)))  # ignore initial 0.50s fade-in
    end_idx = n - 8
    for i in range(start_idx, end_idx):
        pre_lo = max(0, i - 40)
        pre_hi = max(pre_lo + 1, i - 2)
        post_hi = min(n, i + 12)
        pre_avg = (prefix[pre_hi] - prefix[pre_lo]) / float(pre_hi - pre_lo)
        post_avg = (prefix[post_hi] - prefix[i]) / float(post_hi - i)
        post_db = _power_to_db(post_avg)
        if post_db < min_post_db:
            continue
        jump_db = 10.0 * math.log10((post_avg + 1e-12) / (max(pre_avg, pre_floor) + 1e-12))
        if jump_db > 6.0:
            jumps.append((i, jump_db, post_db))

    if not jumps:
        return []

    # Non-maximum suppression within 1.2s keeping highest jump_db.
    jumps.sort(key=lambda item: item[1], reverse=True)
    selected: list[tuple[int, float, float]] = []
    min_sep_frames = int(round(1.2 / HOP_SEC))
    for cand in jumps:
        if all(abs(cand[0] - kept[0]) >= min_sep_frames for kept in selected):
            selected.append(cand)

    selected.sort(key=lambda item: item[0])
    out: list[dict[str, Any]] = []
    for idx, jump_db, post_db in selected:
        t_sec = round(min(max(idx * HOP_SEC, 0.0), duration_sec), 3)
        out.append({
            'time': t_sec,
            'jump_db': round(jump_db, 2),
            'low_band_db': round(post_db, 2),
        })
    return out


def _compute_cut_sync(
    cut_timestamps: Sequence[float] | None,
    beat_times: list[float],
    strong_onsets: list[float],
    bpm_confidence: float,
) -> tuple[float, str, int, int]:
    """Measure fraction of scene cuts landing within +-120 ms of a beat or strong onset."""
    if not cut_timestamps:
        return 0.0, 'speech_clause_synced', 0, 0

    valid_cuts = [float(c) for c in cut_timestamps if isinstance(c, (int, float)) and math.isfinite(float(c)) and float(c) >= 0.0]
    if not valid_cuts:
        return 0.0, 'speech_clause_synced', 0, 0

    anchors: list[float] = []
    if beat_times and bpm_confidence >= 0.22:
        anchors.extend(beat_times)
    anchors.extend(strong_onsets)
    if not anchors:
        return 0.0, 'speech_clause_synced', len(valid_cuts), 0

    anchors.sort()
    synced = 0
    for c in valid_cuts:
        # Linear scan is tiny (<250 anchors) and clean; check nearest anchor within +-120 ms.
        best_dist = min(abs(c - a) for a in anchors)
        if best_dist <= 0.120:
            synced += 1

    ratio = round(synced / len(valid_cuts), 4)
    if ratio >= 0.55:
        mode = 'beat_synced'
    elif ratio >= 0.30:
        mode = 'hybrid_beat_and_clause'
    else:
        mode = 'speech_clause_synced'
    return ratio, mode, len(valid_cuts), synced


def _detect_sfx_events(
    rms: list[float],
    rms_db: list[float],
    crest: list[float],
    band_energy: list[list[float]],
    centroid_hz: list[float],
    odf: list[float],
    cut_timestamps: Sequence[float] | None,
    bass_drops: list[dict[str, Any]],
    duration_sec: float,
    bpm_confidence: float,
) -> list[dict[str, Any]]:
    """Spot sharp non-sustained SFX transients & cut risers, mapped to Sadeq Studio SFX cues."""
    n = len(rms)
    if n < 10:
        return []

    cuts = [
        float(c)
        for c in (cut_timestamps or [])
        if isinstance(c, (int, float)) and math.isfinite(float(c)) and 0.0 <= float(c) <= duration_sec
    ]
    drop_times = [float(d['time']) for d in bass_drops]

    def _is_near_cut(t_sec: float, tol: float = 0.18) -> bool:
        return any(abs(t_sec - c) <= tol for c in cuts)

    events: list[dict[str, Any]] = []

    # --- 1) Riser Detector (`riser_soft`): rising energy ramp >350 ms leading into a cut or bass drop ---
    # 5-frame (100 ms) smoothed RMS in dB.
    smooth_db = [0.0] * n
    for i in range(n):
        lo = max(0, i - 2)
        hi = min(n, i + 3)
        smooth_db[i] = sum(rms_db[lo:hi]) / float(hi - lo)

    riser_targets: list[tuple[float, bool]] = [(c, True) for c in cuts]
    for dt in drop_times:
        if not any(abs(dt - c) <= 0.25 for c in cuts):
            riser_targets.append((dt, False))

    for target_t, is_cut in riser_targets:
        end_i = int(round((target_t - 0.02) / HOP_SEC))
        if end_i < 20 or end_i >= n:
            continue
        best_riser: tuple[float, int, int, float] | None = None
        # Test candidate ramp lengths from 400 ms to 900 ms.
        for ramp_frames in (20, 28, 36, 44):
            start_i = end_i - ramp_frames
            if start_i < 0:
                continue
            seg = smooth_db[start_i:end_i + 1]
            m = len(seg)
            if m < 19:
                continue
            start_lvl = min(seg[:3])
            end_lvl = max(seg[-3:])
            delta_db = end_lvl - start_lvl
            if delta_db < 6.0 or end_lvl < -36.0:
                continue
            # Pearson correlation with linear ramp.
            mean_x = (m - 1) * 0.5
            mean_y = sum(seg) / m
            cov = 0.0
            var_x = 0.0
            var_y = 0.0
            for k, yv in enumerate(seg):
                dx = k - mean_x
                dy = yv - mean_y
                cov += dx * dy
                var_x += dx * dx
                var_y += dy * dy
            if var_x <= 0.0 or var_y <= 1e-9:
                continue
            corr = cov / math.sqrt(var_x * var_y)
            if corr >= 0.78:
                score = corr * min(delta_db, 18.0)
                if best_riser is None or score > best_riser[0]:
                    best_riser = (score, start_i, end_i, delta_db)

        if best_riser is not None:
            _score, start_i, end_i, delta_db = best_riser
            dur_ms = int(round((end_i - start_i) * HOP_SEC * 1000.0))
            if dur_ms >= 360:
                mid_i = (start_i + end_i) // 2
                be_mid = band_energy[mid_i]
                tot_mid = sum(be_mid) + 1e-18
                events.append({
                    'time': round(start_i * HOP_SEC, 3),
                    'peak_time': round(target_t, 3),
                    'duration_ms': dur_ms,
                    'cue': 'riser_soft',
                    'confidence': round(min(0.95, 0.55 + 0.025 * min(delta_db, 16.0)), 3),
                    'spectral_centroid_hz': round(centroid_hz[mid_i], 1),
                    'low_ratio': round(be_mid[0] / tot_mid, 3),
                    'high_ratio': round((be_mid[4] + be_mid[5]) / tot_mid, 3),
                    'near_cut': is_cut,
                })

    # --- 2) Sharp Non-Sustained Transients (`thump_soft`, `whoosh_soft`, `pop_subtle`, `tick_muted`) ---
    low_db = [_power_to_db(row[0]) for row in band_energy]
    mid_db = [_power_to_db(row[1] + row[2] + row[3] + row[4]) for row in band_energy]
    high_db = [_power_to_db(row[4] + row[5]) for row in band_energy]

    med_rms = _local_ring_median(rms_db, half_win=25, exclude_half=5, stride=2)
    med_low = _local_ring_median(low_db, half_win=25, exclude_half=5, stride=2)
    med_mid = _local_ring_median(mid_db, half_win=25, exclude_half=5, stride=2)
    med_high = _local_ring_median(high_db, half_win=25, exclude_half=4, stride=2)

    # Also compute per-band local linear medians for background-subtracted transient spectrum!
    med_bands_lin: list[list[float]] = []
    for b in range(6):
        b_col = [row[b] for row in band_energy]
        med_bands_lin.append(_local_ring_median(b_col, half_win=25, exclude_half=5, stride=2))

    # Global band P90 levels prevent triggering on near-silent quantization noise.
    low_p90 = _percentile(sorted(low_db), 0.90)
    mid_p90 = _percentile(sorted(mid_db), 0.90)
    high_p90 = _percentile(sorted(high_db), 0.90)

    def _measure_duration_ms(track_db: list[float], med_track: list[float], pk: int) -> int:
        pk_val = track_db[pk]
        thresh = max(pk_val - 10.0, med_track[pk] + 3.0)
        left = pk
        while left > 0 and (pk - left) < 22 and track_db[left - 1] >= thresh:
            left -= 1
        right = pk
        while right < n - 1 and (right - pk) < 22 and track_db[right + 1] >= thresh:
            right += 1
        return (right - left + 1) * 20

    def _excess_spectrum(pk: int) -> tuple[float, float, float, float]:
        """Compute (centroid_hz, low_ratio, mid_ratio, high_ratio) on background-subtracted energy."""
        ex = [0.0] * 6
        lo = max(0, pk - 1)
        hi = min(n, pk + 2)
        for b in range(6):
            pk_e = max(band_energy[j][b] for j in range(lo, hi))
            ex[b] = max(0.0, pk_e - med_bands_lin[b][pk])
        tot = sum(ex)
        if tot <= 1e-14:
            row = band_energy[pk]
            tot = sum(row) + 1e-18
            ex = list(row)
        c_hz = sum(BAND_CENTERS_HZ[b] * ex[b] for b in range(6)) / tot
        l_rat = ex[0] / tot
        m_rat = (ex[1] + ex[2] + ex[3] + ex[4]) / tot
        h_rat = (ex[4] + ex[5]) / tot
        return c_hz, l_rat, m_rat, h_rat

    candidates: list[dict[str, Any]] = []

    # 2a) High-band crisp transient scan (`pop_subtle` / `tick_muted`).
    high_floor_active = max(-44.0, high_p90 - 18.0)
    for i in range(1, n - 1):
        v = high_db[i]
        if v < high_floor_active:
            continue
        jump = v - med_high[i]
        if jump < 8.0:
            continue
        if v < high_db[i - 1] or v < high_db[i + 1]:
            continue
        dur_ms = _measure_duration_ms(high_db, med_high, i)
        if not (20 <= dur_ms <= 120):
            continue
        c_hz, l_rat, m_rat, h_rat = _excess_spectrum(i)
        if c_hz < 1600.0 and h_rat < 0.40:
            continue
        t_sec = round(i * HOP_SEC, 3)
        near_cut = _is_near_cut(t_sec)
        local_crest = max(crest[max(0, i - 1):min(n, i + 2)])
        if dur_ms < 40:
            # Single-frame (<40 ms) spike must be a strong, impulsive high-frequency tick/click.
            if not (v >= -30.0 and c_hz >= 3600.0 and local_crest >= 3.2):
                continue
            cue = 'tick_muted'
        elif dur_ms <= 60 and c_hz >= 3600.0 and local_crest >= 3.2:
            cue = 'tick_muted'
        else:
            cue = 'pop_subtle'
        conf = min(0.98, 0.50 + 0.02 * min(jump, 20.0) + (0.08 if near_cut else 0.0))
        candidates.append({
            'time': t_sec,
            'duration_ms': dur_ms,
            'cue': cue,
            'confidence': round(conf, 3),
            'spectral_centroid_hz': round(c_hz, 1),
            'low_ratio': round(l_rat, 3),
            'high_ratio': round(h_rat, 3),
            'near_cut': near_cut,
            '_priority': 3,
        })

    # 2b) Broadband mid sweep scan (`whoosh_soft`, 120..360 ms, 300..3500 Hz).
    mid_floor_active = max(-42.0, mid_p90 - 16.0)
    for i in range(2, n - 2):
        v = mid_db[i]
        if v < mid_floor_active:
            continue
        jump = v - med_mid[i]
        if jump < 6.5:
            continue
        if v < mid_db[i - 1] or v < mid_db[i + 1]:
            continue
        dur_ms = _measure_duration_ms(mid_db, med_mid, i)
        if not (120 <= dur_ms <= 360):
            continue
        c_hz, l_rat, m_rat, h_rat = _excess_spectrum(i)
        if m_rat >= 0.50 and l_rat < 0.45 and 300.0 <= c_hz <= 3600.0:
            t_sec = round(i * HOP_SEC, 3)
            near_cut = _is_near_cut(t_sec)
            conf = min(0.95, 0.48 + 0.02 * min(jump, 18.0) + (0.10 if near_cut else 0.0))
            candidates.append({
                'time': t_sec,
                'duration_ms': dur_ms,
                'cue': 'whoosh_soft',
                'confidence': round(conf, 3),
                'spectral_centroid_hz': round(c_hz, 1),
                'low_ratio': round(l_rat, 3),
                'high_ratio': round(h_rat, 3),
                'near_cut': near_cut,
                '_priority': 2,
            })

    # 2c) Low sub-impact scan (`thump_soft`, <200 Hz, near cuts or standout low impact).
    low_floor_active = max(-40.0, low_p90 - 14.0)
    low_peaks_jumps: list[tuple[int, float]] = []
    for i in range(1, n - 1):
        v = low_db[i]
        if v < low_floor_active:
            continue
        jump = v - med_low[i]
        if jump < 6.5:
            continue
        if v < low_db[i - 1] or v < low_db[i + 1]:
            continue
        low_peaks_jumps.append((i, jump))

    # Avoid spamming every steady beat kick as SFX; trigger on cut-aligned impacts, bass-drop
    # impacts, standout spikes above typical kick amplitude, or sparse non-beat tracks.
    med_low_peak_db = _percentile(sorted(low_db[i] for i, _ in low_peaks_jumps), 0.50) if low_peaks_jumps else -96.0
    for i, jump in low_peaks_jumps:
        t_sec = round(i * HOP_SEC, 3)
        near_cut = _is_near_cut(t_sec)
        near_drop = any(abs(t_sec - dt) <= 0.20 for dt in drop_times)
        standout = low_db[i] >= med_low_peak_db + 4.0
        is_isolated = bpm_confidence < 0.35 and jump >= 8.5
        if not (near_cut or near_drop or standout or is_isolated):
            continue
        dur_ms = _measure_duration_ms(low_db, med_low, i)
        if not (40 <= dur_ms <= 360):
            # Bass drops can sustain slightly longer than 360 ms, still mark their initial impact!
            if near_drop or near_cut:
                dur_ms = min(max(dur_ms, 60), 340)
            else:
                continue
        c_hz, l_rat, _m_rat, h_rat = _excess_spectrum(i)
        if l_rat < 0.45 and c_hz > 280.0:
            continue
        conf = min(0.96, 0.52 + 0.02 * min(jump, 18.0) + (0.10 if near_cut or near_drop else 0.0))
        candidates.append({
            'time': t_sec,
            'duration_ms': dur_ms,
            'cue': 'thump_soft',
            'confidence': round(conf, 3),
            'spectral_centroid_hz': round(c_hz, 1),
            'low_ratio': round(l_rat, 3),
            'high_ratio': round(h_rat, 3),
            'near_cut': near_cut,
            '_priority': 2 if (near_cut or near_drop) else 1,
        })

    # Merge transient candidates within 120 ms keeping highest (confidence, priority).
    candidates.sort(key=lambda e: (e['confidence'], e['_priority']), reverse=True)
    kept_transients: list[dict[str, Any]] = []
    for cand in candidates:
        if all(abs(cand['time'] - k['time']) >= 0.120 for k in kept_transients):
            clean = {k: v for k, v in cand.items() if not k.startswith('_')}
            kept_transients.append(clean)
        if len(kept_transients) >= 35:
            break

    events.extend(kept_transients)
    events.sort(key=lambda e: (e['time'], -e['confidence']))
    return events[:40]


def _classify_music_profile(
    rms_db: list[float],
    band_energy: list[list[float]],
    bpm_confidence: float,
) -> tuple[bool, str, dict[str, Any]]:
    """Classify `has_music_bed` and `music_energy_profile` + return RMS/band summary."""
    n = len(rms_db)
    if n == 0:
        return False, 'ambient_minimal', {
            'hop_ms': 20,
            'frame_count': 0,
            'rms_p20_db': -96.0,
            'rms_p50_db': -96.0,
            'rms_p90_db': -96.0,
            'dynamic_range_db': 0.0,
            'low_band_share': 0.0,
            'speech_band_share': 0.0,
            'high_band_share': 0.0,
        }

    s_db = sorted(rms_db)
    p20 = _percentile(s_db, 0.20)
    p50 = _percentile(s_db, 0.50)
    p80 = _percentile(s_db, 0.80)
    p90 = _percentile(s_db, 0.90)
    p95 = _percentile(s_db, 0.95)
    dyn = round(max(0.0, p90 - p20), 2)

    tot_low = sum(row[0] for row in band_energy)
    tot_speech = sum(row[1] + row[2] + row[3] for row in band_energy)
    tot_high = sum(row[4] + row[5] for row in band_energy)
    tot_all = tot_low + tot_speech + tot_high + 1e-18

    low_share = tot_low / tot_all
    speech_share = tot_speech / tot_all
    high_share = tot_high / tot_all

    active_ratio = sum(1 for v in rms_db if v > max(-42.0, p90 - 20.0)) / float(n)
    max_db = s_db[-1]

    summary = {
        'hop_ms': 20,
        'frame_count': n,
        'rms_p20_db': round(p20, 2),
        'rms_p50_db': round(p50, 2),
        'rms_p90_db': round(p90, 2),
        'dynamic_range_db': dyn,
        'low_band_share': round(low_share, 4),
        'speech_band_share': round(speech_share, 4),
        'high_band_share': round(high_share, 4),
    }

    if max_db < -55.0:
        return False, 'ambient_minimal', summary

    # Continuous floor during non-peak windows OR strong rhythmic music beat pulse.
    continuous_floor = (p20 > -40.0) and ((p80 - p20) < 24.0)
    rhythmic_pulse = (bpm_confidence >= 0.35) and (active_ratio >= 0.20) and (low_share >= 0.15 or p90 > -28.0)
    has_music_bed = bool(continuous_floor or rhythmic_pulse)

    # Profile classification strictly within the 4 canonical profiles.
    if bpm_confidence >= 0.40 and (low_share >= 0.15 or not (speech_share >= 0.72 and p90 - p20 > 14.0)):
        profile = 'music_driven_montage'
    elif active_ratio < 0.32 and (p95 - p50) > 16.0 and bpm_confidence < 0.30:
        profile = 'foley_only'
        has_music_bed = False
    elif speech_share >= 0.55 and (p90 - p20) >= 8.0 and bpm_confidence < 0.45:
        profile = 'speech_dominant_ducked'
    elif has_music_bed and p50 > -26.0 and (low_share >= 0.22 or bpm_confidence >= 0.32):
        profile = 'music_driven_montage'
    else:
        profile = 'ambient_minimal'

    return has_music_bed, profile, summary


def _build_arabic_summary(
    *,
    has_audio: bool,
    integrated_lufs: float | None,
    true_peak_dbtp: float | None,
    bpm: float | None,
    bpm_confidence: float,
    has_music_bed: bool,
    profile: str,
    beat_sync_ratio: float,
    cut_sync_mode: str,
    cuts_analyzed: int,
    bass_drops: list[dict[str, Any]],
    sfx_events: list[dict[str, Any]],
) -> str:
    if not has_audio:
        return 'لا يوجد مسار صوتي في الملف.'

    profile_ar = {
        'music_driven_montage': 'مونتاج موسيقي إيقاعي',
        'speech_dominant_ducked': 'حوار أساسي مع خلفية موسيقية مخفّضة' if has_music_bed else 'حوار مباشر بدون خلفية موسيقية',
        'ambient_minimal': 'خلفية هادئة خفيفة',
        'foley_only': 'مؤثرات وصوت محيطي متقطع',
    }.get(profile, profile)

    parts: list[str] = [f'النمط الصوتي: {profile_ar}.']
    if integrated_lufs is not None:
        tp_part = f' (ذروة {true_peak_dbtp:.1f} dBTP)' if true_peak_dbtp is not None else ''
        parts.append(f'الجهارة {integrated_lufs:.1f} LUFS{tp_part}.')
    if bpm is not None and bpm_confidence >= 0.20:
        parts.append(f'الإيقاع التقديري {bpm:.0f} BPM (ثقة {int(round(bpm_confidence * 100))}%).')
    if cuts_analyzed > 0:
        sync_pct = int(round(beat_sync_ratio * 100))
        if cut_sync_mode == 'beat_synced':
            parts.append(f'القصّات متزامنة مع الإيقاع بنسبة {sync_pct}%.')
        elif cut_sync_mode == 'hybrid_beat_and_clause':
            parts.append(f'تزامن هجين بين الإيقاع والجُمل بنسبة {sync_pct}%.')
        else:
            parts.append(f'القصّات تتبع الكلام والمحتوى (تزامن إيقاعي {sync_pct}%).')
    if bass_drops:
        times_str = '، '.join(f'{d["time"]:.1f}s' for d in bass_drops[:3])
        parts.append(f'رصد {len(bass_drops)} هبوط/تصاعد باس ({times_str}).')
    if sfx_events:
        uniq_cues = list(dict.fromkeys(e['cue'] for e in sfx_events))
        parts.append(f'رصد {len(sfx_events)} مؤثر صوتي ({", ".join(uniq_cues[:4])}).')

    return ' '.join(parts)


def analyze_audio(
    media_path: str | Path,
    cut_timestamps: Sequence[float] | None = None,
    data_dir: str | Path | None = None,
    *,
    max_duration_sec: float | None = 180.0,
    force_stdlib: bool = False,
    force_native_beats: bool = False,
) -> dict[str, Any]:
    """Analyze local audio/video file for loudness, music bed, BPM/beats, beat-sync & SFX cues.

    Uses optional high-precision `librosa` beat/onset tracking automatically when importable
    (reporting `beat_engine='librosa'`), falling back cleanly to the native NumPy/stdlib
    spectral-flux tracker (`beat_engine='native_flux'`). Source media is strictly read-only.
    """
    del data_dir  # Reserved for caller signature symmetry; zero disk writes needed.
    t0 = time.monotonic()
    src = Path(media_path).expanduser()
    if not src.is_file():
        raise FileNotFoundError(f'Media file not found: {src}')

    ffmpeg = _find_binary('ffmpeg', 'SADEQ_FFMPEG')
    use_numpy = (np is not None) and (not force_stdlib)
    use_librosa = has_librosa() and use_numpy and (not force_native_beats)

    if use_numpy:
        has_audio, feats = _extract_features_numpy(src, ffmpeg, max_duration_sec)
    else:
        has_audio, feats = _extract_features_stdlib(src, ffmpeg, max_duration_sec)

    if not has_audio:
        dur = _probe_duration(src)
        cuts_n = len(list(cut_timestamps)) if cut_timestamps else 0
        return {
            'available': True,
            'has_audio': False,
            'backend': 'numpy' if use_numpy else 'stdlib',
            'beat_engine': 'librosa' if use_librosa else 'native_flux',
            'duration_sec': dur,
            'elapsed_sec': round(time.monotonic() - t0, 3),
            'integrated_lufs': None,
            'loudness_range_lu': None,
            'true_peak_dbtp': None,
            'mean_volume_db': None,
            'has_music_bed': False,
            'music_energy_profile': 'ambient_minimal',
            'bpm': None,
            'bpm_confidence': 0.0,
            'beat_times': [],
            'onset_times': [],
            'beat_sync_ratio': 0.0,
            'cut_sync_mode': 'speech_clause_synced',
            'cuts_analyzed': cuts_n,
            'cuts_synced': 0,
            'bass_drops': [],
            'bass_drop_times': [],
            'sfx_events': [],
            'sfx_counts': {cue: 0 for cue in VALID_SFX_CUES},
            'energy_envelope_summary': {
                'hop_ms': 20,
                'frame_count': 0,
                'rms_p20_db': -96.0,
                'rms_p50_db': -96.0,
                'rms_p90_db': -96.0,
                'dynamic_range_db': 0.0,
                'low_band_share': 0.0,
                'speech_band_share': 0.0,
                'high_band_share': 0.0,
            },
            'audio_summary_ar': _build_arabic_summary(
                has_audio=False,
                integrated_lufs=None,
                true_peak_dbtp=None,
                bpm=None,
                bpm_confidence=0.0,
                has_music_bed=False,
                profile='ambient_minimal',
                beat_sync_ratio=0.0,
                cut_sync_mode='speech_clause_synced',
                cuts_analyzed=cuts_n,
                bass_drops=[],
                sfx_events=[],
            ),
        }

    duration_sec = round(float(feats['duration_sec']), 3)
    loudness = feats['loudness']
    rms: list[float] = feats['rms']
    crest: list[float] = feats['crest']
    band_energy: list[list[float]] = feats['band_energy']
    centroid_hz: list[float] = feats['centroid_hz']
    rms_db = [_amp_to_db(v) for v in rms]

    odf = _compute_onset_envelope(band_energy)
    beat_engine = 'native_flux'
    onset_times: list[float] = []
    if use_librosa and feats.get('samples_f32') is not None:
        try:
            bpm, bpm_confidence, beat_times, strong_onsets, onset_times = _estimate_tempo_and_beats_librosa(
                feats['samples_f32'],
                duration_sec,
            )
            beat_engine = 'librosa'
        except Exception:
            bpm, bpm_confidence, beat_times, strong_onsets = _estimate_tempo_and_beats(odf, duration_sec)
            onset_times = list(strong_onsets)
            beat_engine = 'native_flux'
    else:
        bpm, bpm_confidence, beat_times, strong_onsets = _estimate_tempo_and_beats(odf, duration_sec)
        onset_times = list(strong_onsets)
        beat_engine = 'native_flux'
    bass_drops = _detect_bass_drops(band_energy, duration_sec)
    has_music_bed, music_profile, env_summary = _classify_music_profile(rms_db, band_energy, bpm_confidence)
    beat_sync_ratio, cut_sync_mode, cuts_analyzed, cuts_synced = _compute_cut_sync(
        cut_timestamps,
        beat_times,
        strong_onsets,
        bpm_confidence,
    )
    sfx_events = _detect_sfx_events(
        rms=rms,
        rms_db=rms_db,
        crest=crest,
        band_energy=band_energy,
        centroid_hz=centroid_hz,
        odf=odf,
        cut_timestamps=cut_timestamps,
        bass_drops=bass_drops,
        duration_sec=duration_sec,
        bpm_confidence=bpm_confidence,
    )
    sfx_counts = {cue: 0 for cue in VALID_SFX_CUES}
    for ev in sfx_events:
        cue = ev.get('cue')
        if cue in sfx_counts:
            sfx_counts[cue] += 1

    summary_ar = _build_arabic_summary(
        has_audio=True,
        integrated_lufs=loudness['integrated_lufs'],
        true_peak_dbtp=loudness['true_peak_dbtp'],
        bpm=bpm,
        bpm_confidence=bpm_confidence,
        has_music_bed=has_music_bed,
        profile=music_profile,
        beat_sync_ratio=beat_sync_ratio,
        cut_sync_mode=cut_sync_mode,
        cuts_analyzed=cuts_analyzed,
        bass_drops=bass_drops,
        sfx_events=sfx_events,
    )

    return {
        'available': True,
        'has_audio': True,
        'backend': feats['backend'],
        'beat_engine': beat_engine,
        'duration_sec': duration_sec,
        'elapsed_sec': round(time.monotonic() - t0, 3),
        'integrated_lufs': loudness['integrated_lufs'],
        'loudness_range_lu': loudness['loudness_range_lu'],
        'true_peak_dbtp': loudness['true_peak_dbtp'],
        'mean_volume_db': loudness['mean_volume_db'],
        'has_music_bed': has_music_bed,
        'music_energy_profile': music_profile,
        'bpm': bpm,
        'bpm_confidence': bpm_confidence,
        'beat_times': beat_times,
        'onset_times': onset_times,
        'beat_sync_ratio': beat_sync_ratio,
        'cut_sync_mode': cut_sync_mode,
        'cuts_analyzed': cuts_analyzed,
        'cuts_synced': cuts_synced,
        'bass_drops': bass_drops,
        'bass_drop_times': [d['time'] for d in bass_drops],
        'sfx_events': sfx_events,
        'sfx_counts': sfx_counts,
        'energy_envelope_summary': env_summary,
        'audio_summary_ar': summary_ar,
    }


def _main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description='Fast local audio forensics (loudness, BPM, beat-sync, bass drops, SFX) for Sadeq Studio'
    )
    parser.add_argument('media', help='Path to local audio or video file (read-only)')
    parser.add_argument(
        '--cuts',
        default='',
        help='Optional comma-separated cut timestamps in seconds (e.g. 1.0,2.5,4.0)',
    )
    parser.add_argument('--force-stdlib', action='store_true', help='Force pure-stdlib DSP path')
    parser.add_argument('--force-native-beats', action='store_true', help='Force native_flux beat tracker even if librosa is available')
    args = parser.parse_args(argv)

    cuts: list[float] | None = None
    if args.cuts.strip():
        cuts = [float(x.strip()) for x in args.cuts.split(',') if x.strip()]

    report = analyze_audio(
        args.media,
        cut_timestamps=cuts,
        force_stdlib=args.force_stdlib,
        force_native_beats=args.force_native_beats,
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(_main())
