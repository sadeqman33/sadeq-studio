"""Comprehensive unit and integration tests for Sadeq Studio v0.25.0 motion & QA upgrades:
  - `motion_math.py`: 12-curve `MEASURED_EASES` library, `eval_measured_ease`,
    `overshoot_ratio`, `enforce_no_zero_scale`, and backward compatibility.
  - `export_qa.py`: Post-render motion-craft checks (`dead_frame_runs`,
    `end_hold_sec`, `end_hold_ratio`) integrated cleanly into `inspect_export`
    while preserving the 5 canonical check names and `work` still exemptions.
  - `audio_forensics.py`: Optional `librosa` beat/onset engine (`beat_engine`:
    `'librosa'` vs `'native_flux'`), automatic graceful fallback, octave resistance,
    pure-tone non-hallucination, and strict read-only source handling.
"""

from __future__ import annotations

import array
import hashlib
import json
import math
import subprocess
import tempfile
import unittest
from unittest import mock
import wave
from pathlib import Path

import audio_forensics as af
import export_qa as eqa
import motion_math as mm


BT709_VF = "format=yuv420p,setparams=color_primaries=bt709:color_trc=bt709:colorspace=bt709:range=tv"
BT709_FLAGS = [
    "-c:v", "libx264",
    "-preset", "ultrafast",
    "-crf", "20",
    "-pix_fmt", "yuv420p",
    "-color_primaries", "bt709",
    "-color_trc", "bt709",
    "-colorspace", "bt709",
]


def _run_ffmpeg(args: list[str]) -> None:
    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", *args]
    proc = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120)
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg failed ({proc.returncode}): {proc.stderr}")


def _speech_audio_expr() -> str:
    return (
        "(0.30*sin(2*PI*220*t)+0.20*sin(2*PI*440*t)+0.10*sin(2*PI*880*t))"
        "*(0.65+0.35*sin(2*PI*3*t))"
    )


def _write_mono_wav(path: Path, samples: list[float], sample_rate: int = 44100) -> None:
    pcm = array.array(
        "h",
        (max(-32767, min(32767, int(round(v * 32767.0)))) for v in samples),
    )
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm.tobytes())


def _build_tempo_wav(path: Path, bpm: float, duration_sec: float = 8.0, sample_rate: int = 44100) -> None:
    n = int(round(duration_sec * sample_rate))
    buf = [0.0] * n
    # Subtle warm pad
    for i in range(n):
        t = i / sample_rate
        buf[i] += 0.025 * math.sin(2.0 * math.pi * 220.0 * t)
    period = 60.0 / bpm
    t = 0.0
    while t < duration_sec - 0.1:
        s0 = int(round(t * sample_rate))
        dur_k = min(int(round(0.085 * sample_rate)), n - s0)
        for j in range(dur_k):
            u = j / sample_rate
            freq = 125.0 * math.exp(-u * 14.0) + 48.0
            buf[s0 + j] += 0.42 * math.exp(-u * 26.0) * math.sin(2.0 * math.pi * freq * u)
        t += period
    _write_mono_wav(path, buf, sample_rate=sample_rate)


class TestMeasuredEasesAndNoZeroScale(unittest.TestCase):
    def test_twelve_measured_eases_endpoints_determinism_and_shape(self):
        self.assertEqual(len(mm.MEASURED_EASES), 12)

        monotonic_curves = (
            "soft_land",
            "snap_settle",
            "whip_in",
            "camera_glide",
            "linear_cruise",
            "soft_in_out",
            "gentle_in",
            "whip_exit",
            "crash_out",
        )
        overshoot_curves = ("subtle_overshoot", "micro_pop", "impact_slam")
        self.assertEqual(set(mm.MEASURED_EASES.keys()), set(monotonic_curves) | set(overshoot_curves))

        for name in mm.MEASURED_EASES:
            # Exact boundary clamping
            self.assertEqual(mm.eval_measured_ease(name, -0.5), 0.0)
            self.assertEqual(mm.eval_measured_ease(name, 0.0), 0.0)
            self.assertEqual(mm.eval_measured_ease(name, 1.0), 1.0)
            self.assertEqual(mm.eval_measured_ease(name, 1.5), 1.0)

            # Seek-safe determinism (evaluating backward then forward matches exactly)
            v_a = mm.eval_measured_ease(name, 0.37)
            _ = mm.eval_measured_ease(name, 0.89)
            _ = mm.eval_measured_ease(name, 0.05)
            v_b = mm.eval_measured_ease(name, 0.37)
            self.assertEqual(v_a, v_b, f"Seek drift detected on {name}")

            # Non-finite input guard
            with self.assertRaises(ValueError):
                mm.eval_measured_ease(name, float("nan"))

        # Monotonic curves have 0.0 overshoot and non-decreasing samples
        for name in monotonic_curves:
            self.assertEqual(mm.overshoot_ratio(name), 0.0, f"{name} should not overshoot")
            vals = [mm.eval_measured_ease(name, i / 200.0) for i in range(201)]
            for prev, cur in zip(vals, vals[1:]):
                self.assertGreaterEqual(cur, prev - 1e-7, f"{name} is not monotonic")

        # Characteristic motion craft profiles
        self.assertGreaterEqual(mm.eval_measured_ease("snap_settle", 0.10), 0.45)
        self.assertGreaterEqual(mm.eval_measured_ease("soft_land", 0.50), 0.80)
        self.assertAlmostEqual(mm.eval_measured_ease("linear_cruise", 0.37), 0.37, places=5)
        self.assertAlmostEqual(mm.eval_measured_ease("soft_in_out", 0.50), 0.50, delta=1e-3)
        self.assertAlmostEqual(
            mm.eval_measured_ease("soft_in_out", 0.20) + mm.eval_measured_ease("soft_in_out", 0.80),
            1.0,
            delta=1e-3,
        )
        for exit_name in ("gentle_in", "whip_exit", "crash_out"):
            self.assertLess(mm.eval_measured_ease(exit_name, 0.25), 0.10)

    def test_overshoot_budgets_and_peak_timing(self):
        # Subtle late overshoot strictly <= 9% (0.09)
        sub_ov = mm.overshoot_ratio("subtle_overshoot")
        self.assertGreater(sub_ov, 0.04)
        self.assertLessEqual(sub_ov, mm.MAX_SUBTLE_OVERSHOOT_RATIO)
        samples_sub = [(i / 200.0, mm.eval_measured_ease("subtle_overshoot", i / 200.0)) for i in range(201)]
        t_peak_sub, _ = max(samples_sub, key=lambda pair: pair[1])
        self.assertGreaterEqual(t_peak_sub, 0.55, "subtle_overshoot should peak late")

        # Micro pop is crisp and tight <= 5%
        pop_ov = mm.overshoot_ratio("micro_pop")
        self.assertGreater(pop_ov, 0.01)
        self.assertLessEqual(pop_ov, 0.055)

        # Impact slam hits early and relaxes cleanly to 1.0
        slam_ov = mm.overshoot_ratio("impact_slam")
        self.assertGreater(slam_ov, 0.10)
        self.assertLess(slam_ov, 0.25)
        samples_slam = [(i / 200.0, mm.eval_measured_ease("impact_slam", i / 200.0)) for i in range(201)]
        t_peak_slam, _ = max(samples_slam, key=lambda pair: pair[1])
        self.assertLessEqual(t_peak_slam, 0.40, "impact_slam should peak early")

    def test_measured_ease_aliases_derivatives_and_errors(self):
        alias_pairs = (
            ("softLand", "soft_land"),
            ("snapSettle", "snap_settle"),
            ("popOver", "subtle_overshoot"),
            ("whip", "whip_in"),
            ("glide", "camera_glide"),
            ("cruise", "linear_cruise"),
            ("softInOut", "soft_in_out"),
            ("gentleIn", "gentle_in"),
            ("accelExit", "whip_exit"),
            ("crashOut", "crash_out"),
            ("crashIn", "impact_slam"),
            ("microPop", "micro_pop"),
        )
        for alias, canon in alias_pairs:
            self.assertEqual(mm.resolve_measured_ease_name(alias), canon)
            self.assertAlmostEqual(
                mm.eval_measured_ease(alias, 0.42),
                mm.eval_measured_ease(canon, 0.42),
                places=12,
            )
            self.assertEqual(mm.overshoot_ratio(alias), mm.overshoot_ratio(canon))

        with self.assertRaises(ValueError):
            mm.eval_measured_ease("nonexistent_curve", 0.5)
        with self.assertRaises(ValueError):
            mm.overshoot_ratio("nonexistent_curve")

        # Analytical derivative matches central finite difference
        eps = 1e-5
        for name in ("soft_land", "subtle_overshoot", "whip_exit", "impact_slam"):
            val, deriv = mm.eval_measured_ease_with_derivative(name, 0.35)
            num_deriv = (
                mm.eval_measured_ease(name, 0.35 + eps) - mm.eval_measured_ease(name, 0.35 - eps)
            ) / (2.0 * eps)
            self.assertAlmostEqual(deriv, num_deriv, delta=1e-2, msg=f"Derivative mismatch on {name}")
            self.assertAlmostEqual(val, mm.eval_measured_ease(name, 0.35), places=12)

    def test_enforce_no_zero_scale_and_backward_compatibility(self):
        # Prevents cheap scale(0) or near-zero pop-ins
        for bad in (0.0, -0.5, 0.01, 0.25, 0.39, float("nan"), float("inf")):
            guarded = mm.enforce_no_zero_scale(bad)
            self.assertEqual(guarded, mm.NO_ZERO_SCALE_MIN)
            self.assertGreaterEqual(guarded, 0.30)

        # Oversize mode for identity / logo reveals
        self.assertEqual(mm.enforce_no_zero_scale(0.0, prefer_oversize=True), mm.NO_ZERO_SCALE_OVERSIZE)
        self.assertEqual(mm.enforce_no_zero_scale(0.2, prefer_oversize=True, oversize_scale=1.6), 1.6)

        # Valid starting scales pass through untouched
        for ok_scale in (0.40, 0.60, 0.85, 1.0, 1.45, 2.5):
            self.assertEqual(mm.enforce_no_zero_scale(ok_scale), ok_scale)

        # Custom floor honored
        self.assertEqual(mm.enforce_no_zero_scale(0.50, min_scale=0.60), 0.60)
        self.assertEqual(mm.enforce_no_zero_scale(0.75, min_scale=0.60), 0.75)

        # Existing exports remain intact
        self.assertIn("snappy_card", mm.SPRING_PRESETS)
        self.assertIn("enter", mm.DISNEY_CURVES)
        self.assertAlmostEqual(mm.spring_value(2.0, preset="editorial_settle"), 1.0, delta=1e-3)
        self.assertAlmostEqual(mm.cubic_bezier(1.0, *mm.EXPO_OUT), 1.0, places=6)


class TestExportQaMotionCraftGates(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory(prefix="sadeq_v25_qa_")
        self.tmp = Path(self._td.name)

    def tearDown(self):
        self._td.cleanup()

    def test_pure_frame_metrics_dead_run_boundary_and_end_hold_gates(self):
        # 1) 10s @ 30fps (300 frames) with constant motion -> PASS
        diffs_clean = [5.0] * 299
        flats_clean = [False] * 300
        res_clean = eqa.analyze_frame_motion_metrics(diffs_clean, flats_clean, fps=30.0, duration=10.0)
        self.assertEqual(res_clean["status"], "pass")
        self.assertEqual(res_clean["dead_frame_runs"], [])
        self.assertEqual(res_clean["end_hold_sec"], 0.0)
        self.assertEqual(res_clean["end_hold_ratio"], 0.0)

        # 2) Exactly 3 consecutive static/flat frames mid-video (at threshold == 3) -> PASS
        diffs_3 = [5.0] * 299
        diffs_3[100] = 0.05
        diffs_3[101] = 0.05  # frames 100, 101, 102 identical -> 3 frames (<= 3 allowed)
        flats_3 = [False] * 300
        flats_3[100] = flats_3[101] = flats_3[102] = True
        res_3 = eqa.analyze_frame_motion_metrics(diffs_3, flats_3, fps=30.0, duration=10.0)
        self.assertEqual(res_3["status"], "pass")
        self.assertEqual(res_3["dead_frame_runs"], [])

        # 3) 4 consecutive flat/static frames mid-video (> 3) -> WARN
        diffs_4 = list(diffs_3)
        diffs_4[100] = diffs_4[101] = diffs_4[102] = 0.005  # frames 100..103 frozen -> 4 frames (> 3 flagged)
        flats_4 = list(flats_3)
        flats_4[103] = True
        res_4 = eqa.analyze_frame_motion_metrics(diffs_4, flats_4, fps=30.0, duration=10.0)
        self.assertEqual(res_4["status"], "warn")
        self.assertEqual(len(res_4["dead_frame_runs"]), 1)
        self.assertEqual(res_4["dead_frame_runs"][0]["frames"], 4)
        self.assertEqual(res_4["dead_frame_runs"][0]["start_frame"], 100)
        self.assertEqual(res_4["dead_frame_runs"][0]["end_frame"], 103)
        self.assertFalse(res_4["dead_frame_runs"][0]["exempt"])

        # Subtle smooth dark-UI drift (0.12/255 non-flat) must NOT trigger false dead_frame_runs
        diffs_subtle = [0.12] * 299
        res_subtle = eqa.analyze_frame_motion_metrics(diffs_subtle, [False] * 300, fps=60.0, duration=5.0)
        self.assertEqual(res_subtle["dead_frame_runs"], [])

        # Configurable threshold: raising max_dead_frames=4 exempts the 4-frame dip
        res_4_cfg = eqa.analyze_frame_motion_metrics(
            diffs_4, flats_4, fps=30.0, duration=10.0, max_dead_frames=4
        )
        self.assertEqual(res_4_cfg["status"], "pass")
        self.assertEqual(res_4_cfg["dead_frame_runs"], [])

        # 4) Trailing non-flat end-card hold: 1.0s at end of 10.0s (<= 1.4s & 10% <= 25%) -> PASS
        #    Must NOT be double-flagged as a mid-video dead_frame_run!
        diffs_eh_ok = [5.0] * 299
        for idx in range(270, 299):  # 29 static diffs -> frames 270..299 (30 frames = 1.0s)
            diffs_eh_ok[idx] = 0.0
        res_eh_ok = eqa.analyze_frame_motion_metrics(diffs_eh_ok, [False] * 300, fps=30.0, duration=10.0)
        self.assertEqual(res_eh_ok["status"], "pass")
        self.assertEqual(res_eh_ok["dead_frame_runs"], [])
        self.assertAlmostEqual(res_eh_ok["end_hold_sec"], 1.0, places=3)
        self.assertAlmostEqual(res_eh_ok["end_hold_ratio"], 0.10, places=4)

        # 5) Trailing end-hold > 1.4s (1.8s at end of 10.0s) -> WARN
        diffs_eh_long = [5.0] * 299
        for idx in range(246, 299):  # 54 frames = 1.8s
            diffs_eh_long[idx] = 0.0
        res_eh_long = eqa.analyze_frame_motion_metrics(diffs_eh_long, [False] * 300, fps=30.0, duration=10.0)
        self.assertEqual(res_eh_long["status"], "warn")
        self.assertEqual(res_eh_long["dead_frame_runs"], [])
        self.assertAlmostEqual(res_eh_long["end_hold_sec"], 1.8, places=3)
        self.assertAlmostEqual(res_eh_long["end_hold_ratio"], 0.18, places=4)

        # 6) Trailing end-hold > 25% ratio (1.0s at end of 3.0s = 33.3%) -> WARN
        diffs_eh_rat = [5.0] * 89
        for idx in range(60, 89):  # 30 frames = 1.0s out of 3.0s
            diffs_eh_rat[idx] = 0.0
        res_eh_rat = eqa.analyze_frame_motion_metrics(diffs_eh_rat, [False] * 90, fps=30.0, duration=3.0)
        self.assertEqual(res_eh_rat["status"], "warn")
        self.assertAlmostEqual(res_eh_rat["end_hold_sec"], 1.0, places=3)
        self.assertAlmostEqual(res_eh_rat["end_hold_ratio"], 0.3333, places=3)

        # 7) Intentional static_ranges exempts mid-video run
        res_exempt = eqa.analyze_frame_motion_metrics(
            diffs_4, flats_4, fps=30.0, duration=10.0, static_ranges=[(3.2, 3.6)]
        )
        self.assertEqual(res_exempt["status"], "pass")
        self.assertTrue(res_exempt["dead_frame_runs"][0]["exempt"])

    def test_real_mp4_mid_video_dead_frames_and_end_hold_integration(self):
        # 1) Mid-video 8-frame flat dip (0.27s @ 30fps — below freezedetect 1.5s, caught by dead_frame_runs!)
        mid_dead = self.tmp / "mid_dead_8f.mp4"
        _run_ffmpeg(
            [
                "-f", "lavfi", "-i", "testsrc2=s=360x640:r=30:d=1.0",
                "-f", "lavfi", "-i", "color=c=0x224466:s=360x640:r=30:d=0.30",  # 9 flat frames
                "-f", "lavfi", "-i", "testsrc2=s=360x640:r=30:d=1.0",
                "-f", "lavfi", "-i", f"aevalsrc={_speech_audio_expr()}:s=48000:d=2.3",
                "-filter_complex", f"[0:v][1:v][2:v]concat=n=3:v=1:a=0,{BT709_VF}[v]",
                "-map", "[v]", "-map", "3:a",
                "-af", "loudnorm=I=-14:TP=-1.5:LRA=7",
                *BT709_FLAGS,
                "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "192k",
                "-movflags", "+faststart",
                "-shortest",
                str(mid_dead),
            ]
        )
        sha_before = hashlib.sha256(mid_dead.read_bytes()).hexdigest()
        rep = eqa.inspect_export(mid_dead, expected_width=360, expected_height=640, expected_fps=30)
        # Strictly read-only
        self.assertEqual(hashlib.sha256(mid_dead.read_bytes()).hexdigest(), sha_before)

        # Preserves exact 5 canonical check names
        self.assertEqual(
            [c["name"] for c in rep["checks"]],
            ["stream_metadata", "black_frames", "frozen_frames", "audio_loudness", "color_fidelity"],
        )
        mc = rep["motion_craft"]
        self.assertEqual(mc["status"], "warn")
        self.assertGreaterEqual(len(mc["dead_frame_runs"]), 1)
        self.assertGreaterEqual(mc["dead_frame_runs"][0]["frames"], 6)
        self.assertLessEqual(mc["end_hold_sec"], 0.15)
        self.assertTrue(rep["passed"])  # warning gate only

        frz = next(c for c in rep["checks"] if c["name"] == "frozen_frames")
        self.assertEqual(frz["status"], "warn")
        self.assertEqual(frz["details"]["dead_frame_runs"], mc["dead_frame_runs"])

        # Exempting via `work` still clip clears the warning back to PASS
        work_still = {
            "timeline": [
                {"id": "c1", "kind": "video", "duration": 1.0},
                {"id": "c2", "kind": "still", "duration": 0.35},
                {"id": "c3", "kind": "video", "duration": 1.0},
            ]
        }
        rep_ex = eqa.inspect_export(mid_dead, work=work_still)
        self.assertEqual(rep_ex["motion_craft"]["status"], "pass")
        self.assertEqual(rep_ex["status"], "pass")

        # 2) Long trailing non-flat static end-card hold (3.5s moving + 1.8s cloned end card -> WARN)
        long_hold = self.tmp / "long_end_hold.mp4"
        _run_ffmpeg(
            [
                "-f", "lavfi", "-i", "testsrc2=s=360x640:r=30:d=3.5",
                "-f", "lavfi", "-i", f"aevalsrc={_speech_audio_expr()}:s=48000:d=5.3",
                "-vf", f"tpad=stop_mode=clone:stop_duration=1.8,{BT709_VF}",
                "-af", "loudnorm=I=-14:TP=-1.5:LRA=7",
                *BT709_FLAGS,
                "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "192k",
                "-movflags", "+faststart",
                "-shortest",
                str(long_hold),
            ]
        )
        rep_lh = eqa.inspect_export(long_hold)
        mc_lh = rep_lh["motion_craft"]
        self.assertEqual(mc_lh["status"], "warn")
        self.assertEqual(mc_lh["dead_frame_runs"], [])
        self.assertGreater(mc_lh["end_hold_sec"], 1.4)
        self.assertGreater(mc_lh["end_hold_ratio"], 0.25)

        # 3) Clean short trailing end-card hold (4.8s moving + 0.8s cloned end card -> PASS)
        ok_hold = self.tmp / "ok_end_hold.mp4"
        _run_ffmpeg(
            [
                "-f", "lavfi", "-i", "testsrc2=s=360x640:r=30:d=4.8",
                "-f", "lavfi", "-i", f"aevalsrc={_speech_audio_expr()}:s=48000:d=5.6",
                "-vf", f"tpad=stop_mode=clone:stop_duration=0.8,{BT709_VF}",
                "-af", "loudnorm=I=-14:TP=-1.5:LRA=7",
                *BT709_FLAGS,
                "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "192k",
                "-movflags", "+faststart",
                "-shortest",
                str(ok_hold),
            ]
        )
        rep_ok = eqa.inspect_export(ok_hold)
        mc_ok = rep_ok["motion_craft"]
        self.assertEqual(mc_ok["status"], "pass", msg=json.dumps(mc_ok, ensure_ascii=False, indent=2))
        self.assertEqual(mc_ok["dead_frame_runs"], [])
        self.assertGreaterEqual(mc_ok["end_hold_sec"], 0.65)
        self.assertLessEqual(mc_ok["end_hold_sec"], 1.10)
        self.assertLessEqual(mc_ok["end_hold_ratio"], 0.20)
        self.assertEqual(rep_ok["status"], "pass")

        # 4) Mid-video truly frozen non-flat patterned frames (cloned 0.45s = ~13 frames mid-video) -> caught!
        mid_frozen = self.tmp / "mid_frozen_nonflat.mp4"
        _run_ffmpeg(
            [
                "-f", "lavfi", "-i", "testsrc2=s=360x640:r=30:d=1.0",
                "-f", "lavfi", "-i", "testsrc2=s=360x640:r=30:d=1.0",
                "-f", "lavfi", "-i", f"aevalsrc={_speech_audio_expr()}:s=48000:d=2.45",
                "-filter_complex", f"[0:v]tpad=stop_mode=clone:stop_duration=0.45[a];[a][1:v]concat=n=2:v=1:a=0,{BT709_VF}[v]",
                "-map", "[v]", "-map", "2:a",
                "-af", "loudnorm=I=-14:TP=-1.5:LRA=7",
                *BT709_FLAGS,
                "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "192k",
                "-movflags", "+faststart",
                "-shortest",
                str(mid_frozen),
            ]
        )
        rep_mf = eqa.inspect_export(mid_frozen)
        mc_mf = rep_mf["motion_craft"]
        self.assertEqual(mc_mf["status"], "warn")
        self.assertGreaterEqual(len(mc_mf["dead_frame_runs"]), 1)
        self.assertEqual(mc_mf["dead_frame_runs"][0]["kind"], "static")
        self.assertGreaterEqual(mc_mf["dead_frame_runs"][0]["frames"], 6)


@unittest.skipUnless(af.is_available(), "Local FFmpeg required for audio forensics")
class TestAudioForensicsLibrosaAndFallback(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory(prefix="sadeq_v25_af_")
        self.tmp = Path(self._td.name)

    def tearDown(self):
        self._td.cleanup()

    def test_beat_engine_reporting_and_fallback(self):
        wav120 = self.tmp / "beat_120.wav"
        _build_tempo_wav(wav120, 120.0, duration_sec=8.0)
        sha_before = hashlib.sha256(wav120.read_bytes()).hexdigest()
        entries_before = sorted(p.name for p in self.tmp.iterdir())

        on_cuts = [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0]
        off_cuts = [0.25, 0.75, 1.75, 2.75, 3.75]

        # Default automatic engine selection
        res = af.analyze_audio(wav120, cut_timestamps=on_cuts)
        expected_engine = "librosa" if af.has_librosa() else "native_flux"
        self.assertEqual(res["beat_engine"], expected_engine)
        self.assertIsNotNone(res["bpm"])
        self.assertAlmostEqual(res["bpm"], 120.0, delta=3.0)
        self.assertGreaterEqual(res["bpm_confidence"], 0.45)
        self.assertGreaterEqual(len(res["beat_times"]), 12)
        self.assertGreaterEqual(len(res["onset_times"]), 10)
        self.assertGreaterEqual(res["beat_sync_ratio"], 0.70)
        self.assertEqual(res["cut_sync_mode"], "beat_synced")

        # Off-beat cuts stay speech_clause_synced regardless of engine
        res_off = af.analyze_audio(wav120, cut_timestamps=off_cuts)
        self.assertEqual(res_off["beat_engine"], expected_engine)
        self.assertLess(res_off["beat_sync_ratio"], 0.30)
        self.assertEqual(res_off["cut_sync_mode"], "speech_clause_synced")

        # Explicit native_flux fallback via force_native_beats=True
        res_nat = af.analyze_audio(wav120, cut_timestamps=on_cuts, force_native_beats=True)
        self.assertEqual(res_nat["beat_engine"], "native_flux")
        self.assertAlmostEqual(res_nat["bpm"], 120.0, delta=3.0)
        self.assertGreaterEqual(res_nat["beat_sync_ratio"], 0.70)

        # Simulated missing librosa environment -> graceful native_flux fallback
        with mock.patch.object(af, "_librosa", None):
            self.assertFalse(af.has_librosa())
            res_nolib = af.analyze_audio(wav120, cut_timestamps=on_cuts)
            self.assertEqual(res_nolib["beat_engine"], "native_flux")
            self.assertAlmostEqual(res_nolib["bpm"], 120.0, delta=3.0)

        # Runtime failure inside librosa tracker -> graceful fallback without crash
        if af.has_librosa():
            with mock.patch.object(af, "_estimate_tempo_and_beats_librosa", side_effect=RuntimeError("boom")):
                res_err = af.analyze_audio(wav120, cut_timestamps=on_cuts)
                self.assertEqual(res_err["beat_engine"], "native_flux")
                self.assertAlmostEqual(res_err["bpm"], 120.0, delta=3.0)

        # Strictly read-only on source directory & file
        self.assertEqual(hashlib.sha256(wav120.read_bytes()).hexdigest(), sha_before)
        self.assertEqual(sorted(p.name for p in self.tmp.iterdir()), entries_before)

    def test_octave_resistance_and_pure_sine_non_hallucination(self):
        wav70 = self.tmp / "k70.wav"
        wav140 = self.tmp / "k140.wav"
        sine_wav = self.tmp / "pure_sine.wav"
        _build_tempo_wav(wav70, 70.0, duration_sec=8.0)
        _build_tempo_wav(wav140, 140.0, duration_sec=8.0)

        # Pure 220 Hz steady tone (no rhythm/beats)
        sr = 44100
        _write_mono_wav(sine_wav, [0.25 * math.sin(2.0 * math.pi * 220.0 * i / sr) for i in range(sr * 5)], sr)

        r70 = af.analyze_audio(wav70)
        r140 = af.analyze_audio(wav140)
        r_sine = af.analyze_audio(sine_wav)

        self.assertAlmostEqual(r70["bpm"], 70.0, delta=3.0)
        self.assertAlmostEqual(r140["bpm"], 140.0, delta=3.0)
        self.assertLess(r_sine["bpm_confidence"], 0.14)
        self.assertEqual(r_sine["beat_times"], [])
        self.assertIn(r_sine["beat_engine"], ("librosa", "native_flux"))


if __name__ == "__main__":
    unittest.main()
