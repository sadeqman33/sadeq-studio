#!/usr/bin/env python3
"""Sadeq Studio v0.26.0 — Broadcast Studio Voice Purification & Polish Engine.

Transforms raw podcast / YouTube / room-mic dialogue into clean, warm, articulate
studio broadcast vocals via a 6-stage pipeline:
  1. Adaptive STFT Spectral Noise-Floor Profiling + Soft-Knee Wiener Gate (.venv-asr SciPy)
     with 3x3 time-frequency smoothing (strips room hiss & AC hum with zero watery artifacts).
  2. Linear High-Pass (85 Hz) removing sub-rumble & plosive thumps.
  3. Dynamic Room De-Boxiness EQ (`adynamicequalizer` at 315 Hz) cutting muddy room echo.
  4. Arabic Broadcast Condenser Sculpting (135 Hz warm body, -1.6 dB 2.95 kHz harshness dip,
     +1.8 dB 3.85 kHz articulation clarity, +2.0 dB 11.2 kHz silky condenser air).
  5. Precision Arabic De-Esser (6.4 kHz taming piercing س / ص / ز sibilance).
  6. Smooth Opto/FET Leveller + Two-Pass Linear EBU R128 `-16.0 LUFS` Isolated Vocal Stem.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent


def asr_python() -> Path:
    return ROOT / ".venv-asr" / "bin" / "python3"


_WIENER_WORKER = r'''
import json, sys, numpy as np, soundfile as sf
from scipy import signal

in_wav, out_wav = sys.argv[1], sys.argv[2]
audio, sr = sf.read(in_wav, always_2d=True)
audio = audio.astype(np.float64)

def measure_band_stats(sig_mono, fs):
    f, t, Z = signal.stft(sig_mono, fs=fs, nperseg=2048, noverlap=1536)
    P = np.abs(Z) ** 2 + 1e-12
    frame_e = np.mean(P, axis=0)
    p12 = np.percentile(frame_e, 12)
    p88 = np.percentile(frame_e, 88)
    snr_db = float(10.0 * np.log10((p88 + 1e-12) / (p12 + 1e-12)))
    noise_db = float(10.0 * np.log10(p12 + 1e-12))
    mud_mask = (f >= 240) & (f <= 420)
    pres_mask = (f >= 2800) & (f <= 6000)
    mud_db = float(10.0 * np.log10(np.mean(P[mud_mask]) + 1e-12))
    pres_db = float(10.0 * np.log10(np.mean(P[pres_mask]) + 1e-12))
    return {"snr_db": round(snr_db, 2), "noise_floor_db": round(noise_db, 2), "mud_db": round(mud_db, 2), "presence_db": round(pres_db, 2)}

before_stats = measure_band_stats(np.mean(audio, axis=1), sr)

out_ch = []
for ch in range(audio.shape[1]):
    x = audio[:, ch]
    f, t, Z = signal.stft(x, fs=sr, nperseg=2048, noverlap=1536, window="hann")
    mag2 = np.abs(Z) ** 2
    frame_e = np.mean(mag2, axis=0)
    # Identify quietest 12% room-tone frames to estimate stationary noise PSD
    thresh = np.percentile(frame_e, 14)
    quiet = frame_e <= max(thresh, 1e-11)
    if np.sum(quiet) < 3:
        noise_psd = np.percentile(mag2, 10, axis=1, keepdims=True)
    else:
        noise_psd = np.median(mag2[:, quiet], axis=1, keepdims=True)

    # Soft-knee Wiener gain with gentle 1.35x oversubtraction and natural -13.5 dB floor
    floor_lin = 10.0 ** (-13.5 / 20.0)
    post_snr = mag2 / np.maximum(noise_psd, 1e-12)
    gain = np.maximum(1.0 - 1.35 / np.maximum(post_snr, 1e-6), 0.0) ** 0.62
    gain = np.maximum(gain, floor_lin)

    # 3x3 separable smoothing eliminates musical-noise birdies completely
    kernel = np.array([[1, 2, 1], [2, 4, 2], [1, 2, 1]], dtype=np.float64) / 16.0
    gain_smooth = signal.convolve2d(gain, kernel, mode="same", boundary="symm")
    _, y = signal.istft(Z * gain_smooth, fs=sr, nperseg=2048, noverlap=1536, window="hann")
    y = y[:len(x)]
    out_ch.append(y)

clean = np.stack(out_ch, axis=1)
sf.write(out_wav, clean, sr, subtype="PCM_24")
after_wiener = measure_band_stats(np.mean(clean, axis=1), sr)
print(json.dumps({"before": before_stats, "after_wiener": after_wiener}))
'''

_MEASURE_WORKER = r'''
import json, sys, numpy as np, soundfile as sf
from scipy import signal

audio, sr = sf.read(sys.argv[1], always_2d=True)
sig = np.mean(audio.astype(np.float64), axis=1)
f, t, Z = signal.stft(sig, fs=sr, nperseg=2048, noverlap=1536)
P = np.abs(Z) ** 2 + 1e-12
frame_e = np.mean(P, axis=0)
p12 = np.percentile(frame_e, 12)
p88 = np.percentile(frame_e, 88)
mud_mask = (f >= 240) & (f <= 420)
pres_mask = (f >= 2800) & (f <= 6000)
print(json.dumps({
    "snr_db": round(float(10.0 * np.log10((p88 + 1e-12) / (p12 + 1e-12))), 2),
    "noise_floor_db": round(float(10.0 * np.log10(p12 + 1e-12)), 2),
    "mud_db": round(float(10.0 * np.log10(np.mean(P[mud_mask]) + 1e-12)), 2),
    "presence_db": round(float(10.0 * np.log10(np.mean(P[pres_mask]) + 1e-12)), 2),
}))
'''


def purify_voice_file(
    input_audio: str | Path,
    output_wav: str | Path,
    *,
    target_lufs: float = -16.0,
    target_tp: float = -2.0,
    warmth_db: float = 1.5,
    clarity_db: float = 1.8,
    air_db: float = 2.0,
    deess_intensity: float = 0.34,
) -> dict[str, Any]:
    """Run the 6-stage Studio Voice Purification chain and return Before/After acoustic metrics."""
    src = Path(input_audio).expanduser().resolve()
    dst = Path(output_wav).expanduser().resolve()
    dst.parent.mkdir(parents=True, exist_ok=True)
    py = asr_python()

    with tempfile.TemporaryDirectory(prefix="sadeq_voice_") as td:
        raw48 = Path(td) / "raw48.wav"
        wiener48 = Path(td) / "wiener48.wav"
        polished = Path(td) / "polished.wav"

        # Extract normalized 48 kHz stereo PCM24 stem
        subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-i", str(src), "-vn", "-ar", "48000", "-ac", "2", "-c:a", "pcm_s24le", str(raw48)],
            check=True,
        )

        # Stage 1: Adaptive STFT Wiener Spectral Noise Suppression
        wiener_metrics: dict[str, Any] = {}
        if py.is_file():
            pw = subprocess.run([str(py), "-c", _WIENER_WORKER, str(raw48), str(wiener48)], capture_output=True, text=True, timeout=90)
            if pw.returncode == 0 and wiener48.is_file():
                wiener_metrics = json.loads(pw.stdout.strip().splitlines()[-1])
            else:
                # Fallback to FFmpeg afftdn if SciPy unavailable
                subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(raw48), "-af", "afftdn=nr=11:nf=-32:tn=1", "-c:a", "pcm_s24le", str(wiener48)], check=True)
        else:
            subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(raw48), "-af", "afftdn=nr=11:nf=-32:tn=1", "-c:a", "pcm_s24le", str(wiener48)], check=True)

        # Stages 2–5: Studio Condenser Vocal Sculpting + Dynamic De-Boxiness + Arabic De-Esser + Smooth Opto Compressor + Gentle Studio Downward Expander
        vocal_af = ",".join([
            "highpass=f=85:poles=2",
            "adynamicequalizer=dfrequency=315:dqfactor=1.6:tfrequency=315:tqfactor=1.6:auto=adaptive:ratio=2.4:range=5:makeup=0:mode=cutabove",
            "equalizer=f=315:t=q:w=1.5:g=-1.8",
            f"equalizer=f=135:t=q:w=0.95:g={warmth_db:.2f}",
            "equalizer=f=2950:t=q:w=1.8:g=-1.6",
            f"equalizer=f=3850:t=q:w=1.1:g={clarity_db:.2f}",
            f"highshelf=f=11200:g={air_db:.2f}",
            f"deesser=i={deess_intensity:.2f}:m=0.42:f=0.5:s=o",
            "acompressor=threshold=-20dB:ratio=2.6:attack=7:release=115:makeup=2.0dB",
            "agate=threshold=-38dB:range=0.22:ratio=2.4:attack=12:release=180:knee=4",
            "alimiter=limit=0.90:attack=3:release=45",
        ])
        subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-i", str(wiener48), "-af", vocal_af, "-ar", "48000", "-ac", "2", "-c:a", "pcm_s24le", str(polished)],
            check=True,
        )

        # Stage 6: Two-Pass Linear EBU R128 Loudness Normalization
        p1 = subprocess.run(
            ["ffmpeg", "-v", "info", "-i", str(polished), "-af", f"loudnorm=I={target_lufs}:TP={target_tp}:LRA=7:print_format=json", "-f", "null", "-"],
            capture_output=True, text=True,
        )
        js = json.loads(p1.stderr[p1.stderr.rfind("{"):p1.stderr.rfind("}") + 1])
        af2 = (
            f"loudnorm=I={target_lufs}:TP={target_tp}:LRA=7:linear=true:"
            f"measured_I={js['input_i']}:measured_TP={js['input_tp']}:"
            f"measured_LRA={js['input_lra']}:measured_thresh={js['input_thresh']}:"
            f"offset={js['target_offset']}"
        )
        subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-i", str(polished), "-af", af2, "-ar", "48000", "-ac", "2", "-c:a", "pcm_s24le", str(dst)],
            check=True,
        )

        final_stats: dict[str, Any] = {}
        if py.is_file():
            pm = subprocess.run([str(py), "-c", _MEASURE_WORKER, str(dst)], capture_output=True, text=True, timeout=60)
            if pm.returncode == 0:
                final_stats = json.loads(pm.stdout.strip().splitlines()[-1])

    before = wiener_metrics.get("before", {})
    after_wiener = wiener_metrics.get("after_wiener", {})
    snr_gain = round(final_stats.get("snr_db", 0.0) - before.get("snr_db", 0.0), 2) if (before and final_stats) else 0.0
    clarity_before = (before.get("presence_db", 0.0) - before.get("mud_db", 0.0)) if before else 0.0
    clarity_after = (final_stats.get("presence_db", 0.0) - final_stats.get("mud_db", 0.0)) if final_stats else 0.0
    clarity_gain = round(clarity_after - clarity_before, 2) if (before and final_stats) else 0.0
    return {
        "ok": True,
        "engine": "voice_purifier_v1_stft_wiener_broadcast_chain",
        "output": str(dst),
        "before": before,
        "after_wiener": after_wiener,
        "after": final_stats,
        "snr_gain_db": snr_gain,
        "clarity_gain_db": clarity_gain,
        "target_lufs": target_lufs,
        "target_tp": target_tp,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Sadeq Studio Broadcast Voice Purifier")
    ap.add_argument("--input", required=True)
    ap.add_argument("--output", required=True)
    ap.add_argument("--lufs", type=float, default=-16.0)
    args = ap.parse_args(argv)
    res = purify_voice_file(args.input, args.output, target_lufs=args.lufs)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
