"""Real FFmpeg 8.1 integration & unit tests for export_qa.py (Sadeq Studio)."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import export_qa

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


def _run_ffmpeg(args):
    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", *args]
    proc = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120)
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg failed ({proc.returncode}): {proc.stderr}")


def _speech_like_audio_expr() -> str:
    """Modulated multi-harmonic signal that behaves like steady speech for EBU R128."""
    return (
        "(0.30*sin(2*PI*220*t)+0.20*sin(2*PI*440*t)+0.10*sin(2*PI*880*t))"
        "*(0.65+0.35*sin(2*PI*3*t))"
    )


def _make_clean_mp4(
    out_path: Path,
    width: int = 1080,
    height: int = 1920,
    fps: int = 30,
    duration: float = 3.0,
    faststart: bool = True,
    bt709: bool = True,
) -> Path:
    vf = BT709_VF if bt709 else "format=yuv420p"
    v_args = (
        list(BT709_FLAGS)
        if bt709
        else ["-c:v", "libx264", "-preset", "ultrafast", "-crf", "20", "-pix_fmt", "yuv420p"]
    )
    extra = ["-movflags", "+faststart"] if faststart else []
    _run_ffmpeg(
        [
            "-f", "lavfi", "-i", f"testsrc2=s={width}x{height}:r={fps}:d={duration}",
            "-f", "lavfi", "-i", f"aevalsrc={_speech_like_audio_expr()}:s=48000:d={duration}",
            "-vf", vf,
            "-af", "loudnorm=I=-14:TP=-1.5:LRA=7",
            *v_args,
            "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "192k",
            *extra,
            "-shortest",
            str(out_path),
        ]
    )
    return out_path


def _check_by_name(report: dict, name: str) -> dict:
    for chk in report["checks"]:
        if chk["name"] == name:
            return chk
    raise AssertionError(f"Check {name!r} not found in {[c['name'] for c in report['checks']]}")


class ExportQaIntegrationTests(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory(prefix="sadeq_export_qa_")
        self.tmp = Path(self._td.name)

    def tearDown(self):
        self._td.cleanup()

    def test_clean_1080x1920_bt709_export_passes(self):
        mp4 = _make_clean_mp4(self.tmp / "clean_1080x1920.mp4", 1080, 1920, 30, 3.0)
        stat_before = (mp4.stat().st_size, mp4.stat().st_mtime_ns)

        report = export_qa.inspect_export(
            mp4,
            expected_width=1080,
            expected_height=1920,
            expected_fps=30,
        )

        # Strictly read-only verification
        stat_after = (mp4.stat().st_size, mp4.stat().st_mtime_ns)
        self.assertEqual(stat_before, stat_after)

        self.assertEqual(report["status"], "pass", msg=json.dumps(report, ensure_ascii=False, indent=2))
        self.assertTrue(report["passed"])
        self.assertEqual(report["failures"], [])
        self.assertEqual(report["warnings"], [])
        self.assertGreater(report["elapsed_ms"], 0.0)
        self.assertTrue(report["summary_ar"])

        meta = _check_by_name(report, "stream_metadata")
        self.assertEqual(meta["status"], "pass")
        self.assertEqual(meta["details"]["video"]["codec_name"], "h264")
        self.assertEqual(meta["details"]["video"]["width"], 1080)
        self.assertEqual(meta["details"]["video"]["height"], 1920)
        self.assertEqual(meta["details"]["video"]["pix_fmt"], "yuv420p")
        self.assertTrue(meta["details"]["video"]["bt709_ok"])
        self.assertEqual(meta["details"]["audio"]["codec_name"], "aac")
        self.assertTrue(meta["details"]["faststart"]["ok"])

        self.assertEqual(_check_by_name(report, "black_frames")["status"], "pass")
        self.assertEqual(_check_by_name(report, "frozen_frames")["status"], "pass")

        audio = _check_by_name(report, "audio_loudness")
        self.assertEqual(audio["status"], "pass")
        self.assertGreaterEqual(audio["details"]["integrated_lufs"], -16.5)
        self.assertLessEqual(audio["details"]["integrated_lufs"], -11.5)
        self.assertLessEqual(audio["details"]["true_peak_dbtp"], -0.3)
        self.assertFalse(audio["details"]["clipping_detected"])

        self.assertEqual(_check_by_name(report, "color_fidelity")["status"], "skipped")

    def test_stream_metadata_catches_bt709_mismatch_and_missing_file(self):
        bad_mp4 = _make_clean_mp4(
            self.tmp / "untagged_no_faststart.mp4",
            width=320,
            height=180,
            fps=24,
            duration=2.0,
            faststart=False,
            bt709=False,
        )
        report = export_qa.inspect_export(
            bad_mp4,
            expected_width=1080,
            expected_height=1920,
            expected_fps=30,
        )
        self.assertEqual(report["status"], "fail")
        self.assertFalse(report["passed"])
        meta = _check_by_name(report, "stream_metadata")
        self.assertEqual(meta["status"], "fail")
        self.assertFalse(meta["details"]["video"]["bt709_ok"])
        self.assertFalse(meta["details"]["faststart"]["ok"])
        joined_fail = " ".join(meta["failures"])
        self.assertIn("BT.709", joined_fail)
        self.assertIn("1080", joined_fail)
        self.assertIn("1920", joined_fail)
        self.assertIn("30", joined_fail)
        self.assertTrue(any("faststart" in w for w in meta["warnings"]))

        # Missing file handled gracefully
        missing_report = export_qa.inspect_export(self.tmp / "does_not_exist.mp4")
        self.assertEqual(missing_report["status"], "fail")
        self.assertFalse(missing_report["passed"])

    def test_black_gap_mid_video_fails_and_brief_dark_transition_warns(self):
        # 1) 2.5s black gap mid-video -> MUST fail black_frames
        black_gap = self.tmp / "black_gap_mid.mp4"
        _run_ffmpeg(
            [
                "-f", "lavfi", "-i", "testsrc2=s=360x640:r=30:d=1.2",
                "-f", "lavfi", "-i", "color=c=black:s=360x640:r=30:d=2.5",
                "-f", "lavfi", "-i", "testsrc2=s=360x640:r=30:d=1.2",
                "-f", "lavfi", "-i", f"aevalsrc={_speech_like_audio_expr()}:s=48000:d=4.9",
                "-filter_complex", f"[0:v][1:v][2:v]concat=n=3:v=1:a=0,{BT709_VF}[v]",
                "-map", "[v]", "-map", "3:a",
                "-af", "loudnorm=I=-14:TP=-1.5:LRA=7",
                *BT709_FLAGS,
                "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "192k",
                "-movflags", "+faststart",
                str(black_gap),
            ]
        )
        rep = export_qa.inspect_export(black_gap)
        blk = _check_by_name(rep, "black_frames")
        self.assertEqual(blk["status"], "fail")
        self.assertFalse(rep["passed"])
        self.assertTrue(any(s["duration"] >= 2.0 and s["severity"] == "fail" for s in blk["details"]["segments"]))

        # 2) Opening black at t=0 for 0.9s (> 0.6s) -> MUST fail black_frames
        black_open = self.tmp / "black_opening.mp4"
        _run_ffmpeg(
            [
                "-f", "lavfi", "-i", "color=c=black:s=360x640:r=30:d=0.9",
                "-f", "lavfi", "-i", "testsrc2=s=360x640:r=30:d=2.1",
                "-f", "lavfi", "-i", f"aevalsrc={_speech_like_audio_expr()}:s=48000:d=3.0",
                "-filter_complex", f"[0:v][1:v]concat=n=2:v=1:a=0,{BT709_VF}[v]",
                "-map", "[v]", "-map", "2:a",
                "-af", "loudnorm=I=-14:TP=-1.5:LRA=7",
                *BT709_FLAGS,
                "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "192k",
                "-movflags", "+faststart",
                str(black_open),
            ]
        )
        rep_open = export_qa.inspect_export(black_open)
        self.assertEqual(_check_by_name(rep_open, "black_frames")["status"], "fail")

        # 3) Brief 1.0s dark transition mid-video (< 2.0s) -> warn ONLY, NOT false fail!
        brief_dark = self.tmp / "brief_dark_mid.mp4"
        _run_ffmpeg(
            [
                "-f", "lavfi", "-i", "testsrc2=s=360x640:r=30:d=1.2",
                "-f", "lavfi", "-i", "color=c=black:s=360x640:r=30:d=1.0",
                "-f", "lavfi", "-i", "testsrc2=s=360x640:r=30:d=1.2",
                "-f", "lavfi", "-i", f"aevalsrc={_speech_like_audio_expr()}:s=48000:d=3.4",
                "-filter_complex", f"[0:v][1:v][2:v]concat=n=3:v=1:a=0,{BT709_VF}[v]",
                "-map", "[v]", "-map", "3:a",
                "-af", "loudnorm=I=-14:TP=-1.5:LRA=7",
                *BT709_FLAGS,
                "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "192k",
                "-movflags", "+faststart",
                str(brief_dark),
            ]
        )
        rep_brief = export_qa.inspect_export(brief_dark)
        blk_brief = _check_by_name(rep_brief, "black_frames")
        self.assertEqual(blk_brief["status"], "warn")
        self.assertTrue(rep_brief["passed"])

    def test_frozen_frame_detected_and_work_still_clip_exempted(self):
        # 2.5s solid steel-blue frozen frame mid-video (non-black!)
        frozen_mp4 = self.tmp / "frozen_mid.mp4"
        _run_ffmpeg(
            [
                "-f", "lavfi", "-i", "testsrc2=s=360x640:r=30:d=1.2",
                "-f", "lavfi", "-i", "color=c=0x336699:s=360x640:r=30:d=2.5",
                "-f", "lavfi", "-i", "testsrc2=s=360x640:r=30:d=1.2",
                "-f", "lavfi", "-i", f"aevalsrc={_speech_like_audio_expr()}:s=48000:d=4.9",
                "-filter_complex", f"[0:v][1:v][2:v]concat=n=3:v=1:a=0,{BT709_VF}[v]",
                "-map", "[v]", "-map", "3:a",
                "-af", "loudnorm=I=-14:TP=-1.5:LRA=7",
                *BT709_FLAGS,
                "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "192k",
                "-movflags", "+faststart",
                str(frozen_mp4),
            ]
        )

        # Without work exemption -> frozen_frames catches warn/fail
        rep = export_qa.inspect_export(frozen_mp4)
        frz = _check_by_name(rep, "frozen_frames")
        self.assertIn(frz["status"], ("warn", "fail"))
        self.assertEqual(_check_by_name(rep, "black_frames")["status"], "pass")
        self.assertTrue(any(s["duration"] >= 1.8 and not s["exempt"] for s in frz["details"]["segments"]))

        # With explicit still-photo clip in work covering [1.2, 3.7] -> exempt & pass!
        work = {
            "timeline": [
                {"id": "c1", "kind": "video", "duration": 1.2},
                {"id": "c2", "kind": "still", "duration": 2.5},
                {"id": "c3", "kind": "video", "duration": 1.2},
            ]
        }
        rep_exempt = export_qa.inspect_export(frozen_mp4, work=work)
        frz_exempt = _check_by_name(rep_exempt, "frozen_frames")
        self.assertEqual(frz_exempt["status"], "pass")
        self.assertTrue(any(s["exempt"] for s in frz_exempt["details"]["segments"]))
        self.assertEqual(rep_exempt["status"], "pass")

        # Severe 3.4s unintentional freeze -> escalates to fail
        severe_frozen = self.tmp / "frozen_severe.mp4"
        _run_ffmpeg(
            [
                "-f", "lavfi", "-i", "testsrc2=s=360x640:r=30:d=0.8",
                "-f", "lavfi", "-i", "color=c=0x336699:s=360x640:r=30:d=3.4",
                "-f", "lavfi", "-i", "testsrc2=s=360x640:r=30:d=0.8",
                "-f", "lavfi", "-i", f"aevalsrc={_speech_like_audio_expr()}:s=48000:d=5.0",
                "-filter_complex", f"[0:v][1:v][2:v]concat=n=3:v=1:a=0,{BT709_VF}[v]",
                "-map", "[v]", "-map", "3:a",
                "-af", "loudnorm=I=-14:TP=-1.5:LRA=7",
                *BT709_FLAGS,
                "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "192k",
                "-movflags", "+faststart",
                str(severe_frozen),
            ]
        )
        rep_sev = export_qa.inspect_export(severe_frozen)
        self.assertEqual(_check_by_name(rep_sev, "frozen_frames")["status"], "fail")
        self.assertFalse(rep_sev["passed"])

    def test_audio_loudness_catches_clipping_and_mid_reel_silence(self):
        # 1) Severe clipped audio (+12 dB overdrive)
        clipped = self.tmp / "clipped_audio.mp4"
        _run_ffmpeg(
            [
                "-f", "lavfi", "-i", "testsrc2=s=360x640:r=30:d=2.5",
                "-f", "lavfi", "-i", "aevalsrc=0.9*sin(2*PI*440*t):s=48000:d=2.5",
                "-vf", BT709_VF,
                "-af", "volume=12dB",
                *BT709_FLAGS,
                "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "192k",
                "-movflags", "+faststart",
                str(clipped),
            ]
        )
        rep = export_qa.inspect_export(clipped)
        aud = _check_by_name(rep, "audio_loudness")
        self.assertEqual(aud["status"], "fail")
        self.assertTrue(aud["details"]["clipping_detected"])
        self.assertGreater(aud["details"]["true_peak_dbtp"], -0.3)
        self.assertFalse(rep["passed"])

        # 2) Quiet audio + 2.4s dead silence mid-reel -> audio_loudness warns
        quiet_silent = self.tmp / "quiet_silence.mp4"
        _run_ffmpeg(
            [
                "-f", "lavfi", "-i", "testsrc2=s=360x640:r=30:d=4.4",
                "-f", "lavfi", "-i", f"aevalsrc={_speech_like_audio_expr()}:s=48000:d=1.0",
                "-f", "lavfi", "-i", "anullsrc=r=48000:cl=mono:d=2.4",
                "-f", "lavfi", "-i", f"aevalsrc={_speech_like_audio_expr()}:s=48000:d=1.0",
                "-filter_complex", "[1:a][2:a][3:a]concat=n=3:v=0:a=1,volume=-18dB[a]",
                "-map", "0:v", "-map", "[a]",
                "-vf", BT709_VF,
                *BT709_FLAGS,
                "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "192k",
                "-movflags", "+faststart",
                str(quiet_silent),
            ]
        )
        rep_qs = export_qa.inspect_export(quiet_silent)
        aud_qs = _check_by_name(rep_qs, "audio_loudness")
        self.assertEqual(aud_qs["status"], "warn")
        self.assertLess(aud_qs["details"]["integrated_lufs"], -24.0)
        self.assertTrue(
            any(s["kind"] == "mid_reel_silence" and s["duration"] > 2.0 for s in aud_qs["details"]["flagged_silences"])
        )

        # 3) Trailing abrupt audio cut (audio cuts to silence for final 2.0s) -> warns
        trailing_cut = self.tmp / "trailing_audio_cut.mp4"
        _run_ffmpeg(
            [
                "-f", "lavfi", "-i", "testsrc2=s=360x640:r=30:d=4.0",
                "-f", "lavfi", "-i", f"aevalsrc={_speech_like_audio_expr()}:s=48000:d=2.0",
                "-f", "lavfi", "-i", "anullsrc=r=48000:cl=mono:d=2.0",
                "-filter_complex", "[1:a][2:a]concat=n=2:v=0:a=1,loudnorm=I=-14:TP=-1.5:LRA=7[a]",
                "-map", "0:v", "-map", "[a]",
                "-vf", BT709_VF,
                *BT709_FLAGS,
                "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "192k",
                "-movflags", "+faststart",
                str(trailing_cut),
            ]
        )
        rep_tc = export_qa.inspect_export(trailing_cut)
        aud_tc = _check_by_name(rep_tc, "audio_loudness")
        self.assertEqual(aud_tc["status"], "warn")
        self.assertTrue(aud_tc["details"]["trailing_audio_cut"])

    def test_color_fidelity_identical_passes_and_red_shift_flags_drift(self):
        src = _make_clean_mp4(self.tmp / "source.mp4", 540, 960, 30, 2.0)

        # Identical re-encode (faithful BT.709 pipeline)
        faithful = self.tmp / "export_faithful.mp4"
        _run_ffmpeg(
            [
                "-i", str(src),
                "-vf", BT709_VF,
                *BT709_FLAGS,
                "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "192k",
                "-movflags", "+faststart",
                str(faithful),
            ]
        )
        rep_ok = export_qa.inspect_export(faithful, source_sample_path=src, source_t=0.5, export_t=0.5)
        col_ok = _check_by_name(rep_ok, "color_fidelity")
        self.assertEqual(col_ok["status"], "pass")
        self.assertLess(col_ok["details"]["max_mean_abs_delta"], 2.0)
        self.assertEqual(rep_ok["status"], "pass")

        # Mild red-channel cooling (~8-12/255) -> flags color drift warning (6 < |ΔR| <= 15)
        cooled = self.tmp / "export_red_cooled.mp4"
        _run_ffmpeg(
            [
                "-i", str(src),
                "-vf", f"colorbalance=rs=-0.20:rm=-0.20:rh=-0.12,{BT709_VF}",
                *BT709_FLAGS,
                "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "192k",
                "-movflags", "+faststart",
                str(cooled),
            ]
        )
        rep_cool = export_qa.inspect_export(cooled, source_sample_path=src, source_t=0.5, export_t=0.5)
        col_cool = _check_by_name(rep_cool, "color_fidelity")
        self.assertEqual(col_cool["status"], "warn", msg=json.dumps(col_cool, ensure_ascii=False, indent=2))
        self.assertLess(col_cool["details"]["delta_mean_rgb"]["r"], -6.0)
        self.assertTrue(rep_cool["passed"])

        # Intentionally red-shifted export -> flags color drift (fail > 15/255)
        shifted = self.tmp / "export_red_shift.mp4"
        _run_ffmpeg(
            [
                "-i", str(src),
                "-vf", f"colorbalance=rs=0.40:rm=0.40:rh=0.25,{BT709_VF}",
                *BT709_FLAGS,
                "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "192k",
                "-movflags", "+faststart",
                str(shifted),
            ]
        )
        rep_bad = export_qa.inspect_export(shifted, source_sample_path=src, source_t=0.5, export_t=0.5)
        col_bad = _check_by_name(rep_bad, "color_fidelity")
        self.assertEqual(col_bad["status"], "fail")
        self.assertGreater(col_bad["details"]["delta_mean_rgb"]["r"], 15.0)
        self.assertFalse(rep_bad["passed"])

        # Pure-stdlib RGB24 histogram helper exactness test (even & odd sample counts)
        buf_even = bytes([10, 20, 30, 20, 40, 60, 30, 60, 90, 40, 80, 120])
        means, meds = export_qa._rgb24_channel_stats_stdlib(buf_even)
        self.assertEqual(means, (25.0, 50.0, 75.0))
        self.assertEqual(meds, (25.0, 50.0, 75.0))

        buf_odd = bytes([10, 100, 200, 10, 100, 200, 100, 250, 50])
        means_o, meds_o = export_qa._rgb24_channel_stats_stdlib(buf_odd)
        self.assertEqual(meds_o, (10.0, 100.0, 200.0))
        self.assertAlmostEqual(means_o[0], 40.0, places=3)

    def test_cli_entrypoint_json_and_exit_codes(self):
        clean = _make_clean_mp4(self.tmp / "cli_clean.mp4", 360, 640, 30, 2.0)
        script = Path(export_qa.__file__).resolve()

        ok = subprocess.run(
            [
                sys.executable, str(script), str(clean),
                "--source", str(clean),
                "--width", "360", "--height", "640", "--fps", "30",
                "--json",
            ],
            capture_output=True, text=True, timeout=60,
        )
        self.assertEqual(ok.returncode, 0, msg=ok.stderr or ok.stdout)
        parsed = json.loads(ok.stdout)
        self.assertEqual(parsed["status"], "pass")
        self.assertTrue(parsed["passed"])
        self.assertEqual(_check_by_name(parsed, "color_fidelity")["status"], "pass")

        bad = subprocess.run(
            [sys.executable, str(script), str(self.tmp / "missing.mp4"), "--json"],
            capture_output=True, text=True, timeout=30,
        )
        self.assertEqual(bad.returncode, 1)
        bad_parsed = json.loads(bad.stdout)
        self.assertEqual(bad_parsed["status"], "fail")
        self.assertFalse(bad_parsed["passed"])

        # Human-readable CLI output + --transcript audit flag
        tr_file = self.tmp / "tr.json"
        tr_file.write_text(
            json.dumps(
                {"status": "transcribed", "duration": 3.0, "segments": [{"start": 0.2, "end": 2.5, "text": "تجربة صوت نظيفة"}]},
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        human = subprocess.run(
            [sys.executable, str(script), str(clean), "--transcript", str(tr_file)],
            capture_output=True, text=True, timeout=60,
        )
        self.assertEqual(human.returncode, 0, msg=human.stderr or human.stdout)
        self.assertIn("PASS", human.stdout)
        self.assertIn("Transcript Audit", human.stdout)


class TranscriptHallucinationAuditTests(unittest.TestCase):
    def test_clean_iraqi_arabic_transcript_passes(self):
        clean_transcript = {
            "status": "transcribed",
            "duration": 9.0,
            "segments": [
                {
                    "start": 0.2,
                    "end": 4.2,
                    "text": "هلا شباب، اليوم راح نجرّب هذا الجهاز ونشوف الفرق الحقيقي بالتصوير",
                    "asr_quality": {"avg_logprob": -0.22, "no_speech_prob": 0.04, "compression_ratio": 1.15},
                    "words": [
                        {"start": 0.20, "end": 0.55, "text": "هلا", "needs_review": False},
                        {"start": 0.56, "end": 0.95, "text": "شباب،", "needs_review": False},
                        {"start": 1.00, "end": 1.38, "text": "اليوم", "needs_review": False},
                        {"start": 1.40, "end": 1.70, "text": "راح", "needs_review": False},
                        {"start": 1.72, "end": 2.15, "text": "نجرّب", "needs_review": False},
                        {"start": 2.16, "end": 2.45, "text": "هذا", "needs_review": False},
                        {"start": 2.46, "end": 2.95, "text": "الجهاز", "needs_review": False},
                        {"start": 2.98, "end": 3.35, "text": "ونشوف", "needs_review": False},
                        {"start": 3.36, "end": 3.72, "text": "الفرق", "needs_review": False},
                        {"start": 3.73, "end": 4.20, "text": "الحقيقي", "needs_review": False},
                    ],
                },
                {
                    "start": 4.5,
                    "end": 8.4,
                    "text": "النتيجة كلش واضحة والإضاءة طبيعية بدون أي تلوين مبالغ بيه",
                    "asr_quality": {"avg_logprob": -0.19, "no_speech_prob": 0.02, "compression_ratio": 1.10},
                    "words": [
                        {"start": 4.50, "end": 4.95, "text": "النتيجة", "needs_review": False},
                        {"start": 4.96, "end": 5.30, "text": "كلش", "needs_review": False},
                        {"start": 5.32, "end": 5.75, "text": "واضحة", "needs_review": False},
                        {"start": 5.78, "end": 6.25, "text": "والإضاءة", "needs_review": False},
                        {"start": 6.26, "end": 6.72, "text": "طبيعية", "needs_review": False},
                        {"start": 6.74, "end": 7.08, "text": "بدون", "needs_review": False},
                        {"start": 7.10, "end": 7.35, "text": "أي", "needs_review": False},
                        {"start": 7.36, "end": 7.82, "text": "تلوين", "needs_review": False},
                        {"start": 7.84, "end": 8.20, "text": "مبالغ", "needs_review": False},
                        {"start": 8.21, "end": 8.40, "text": "بيه", "needs_review": False},
                    ],
                },
            ],
        }
        res = export_qa.audit_transcript_quality(clean_transcript)
        self.assertEqual(res["status"], "pass", msg=json.dumps(res, ensure_ascii=False, indent=2))
        self.assertEqual(res["issues"], [])
        self.assertEqual(res["clean_suggestions_count"], 0)

    def test_catches_arabic_hallucination_loop_and_boilerplate(self):
        bad_transcript = {
            "status": "transcribed",
            "duration": 14.0,
            "segments": [
                {
                    "start": 0.2,
                    "end": 3.5,
                    "text": "مرحباً، هذا شرح سريع عن الخدمة",
                },
                {
                    "start": 4.0,
                    "end": 8.0,
                    "text": "جودة عالية وسعر مناسب جودة عالية وسعر مناسب جودة عالية وسعر مناسب جودة عالية وسعر مناسب",
                },
                {
                    "start": 11.5,
                    "end": 13.6,
                    "text": "اشتركوا في القناة وشكراً للمشاهدة — ترجمة نانسي",
                    "asr_quality": {"no_speech_prob": 0.58, "avg_logprob": -0.95},
                },
            ],
        }
        res = export_qa.audit_transcript_quality(bad_transcript)
        self.assertEqual(res["status"], "fail")
        types = {i["type"] for i in res["issues"]}
        self.assertIn("hallucination_boilerplate", types)
        self.assertIn("repetition_loop", types)
        self.assertGreaterEqual(res["clean_suggestions_count"], 2)
        for issue in res["issues"]:
            self.assertIn("suggestion_ar", issue)
            self.assertTrue(issue["suggestion_ar"].strip())
            self.assertIn(issue["severity"], ("warn", "fail"))

    def test_catches_english_boilerplate_and_cross_segment_loop(self):
        transcript = {
            "status": "transcribed",
            "duration": 10.0,
            "segments": [
                {"start": 0.0, "end": 1.2, "text": "This camera works great"},
                {"start": 1.3, "end": 2.4, "text": "This camera works great"},
                {"start": 2.5, "end": 3.6, "text": "This camera works great"},
                {"start": 8.5, "end": 9.8, "text": "Thank you for watching. Subscribe!", "energy_db": -42.0},
            ],
        }
        res = export_qa.audit_transcript_quality(transcript)
        self.assertEqual(res["status"], "fail")
        types = {i["type"] for i in res["issues"]}
        self.assertIn("repetition_loop", types)
        self.assertIn("hallucination_boilerplate", types)

    def test_catches_collapsed_timestamps_inverted_duration_burst_and_needs_review(self):
        broken_transcript = {
            "status": "transcribed",
            "duration": 6.0,
            "segments": [
                # Inverted segment duration
                {"start": 2.5, "end": 2.1, "text": "مقطع بتوقيت مقلوب"},
                # Collapsed zero-duration words + high needs_review ratio
                {
                    "start": 2.6,
                    "end": 4.2,
                    "text": "كلمات بتوقيت صفري مضغوط",
                    "words": [
                        {"start": 2.60, "end": 2.605, "text": "كلمات", "needs_review": True},
                        {"start": 2.605, "end": 2.61, "text": "بتوقيت", "needs_review": True},
                        {"start": 2.61, "end": 2.615, "text": "صفري", "needs_review": True},
                        {"start": 2.62, "end": 3.20, "text": "مضغوط", "needs_review": True},
                    ],
                },
                # Impossible speech burst (> 9 words/sec over > 1s: 16 words in 1.2s = 13.3 wps)
                {
                    "start": 4.3,
                    "end": 5.5,
                    "text": "واحد اثنين ثلاثة أربعة خمسة ستة سبعة ثمانية تسعة عشرة أحدعش اثنعش ثلطعش أربعطعش خمسطعش سطعش",
                },
            ],
        }
        res = export_qa.audit_transcript_quality(broken_transcript)
        self.assertEqual(res["status"], "fail")
        types = {i["type"] for i in res["issues"]}
        self.assertIn("timestamp_invalid", types)
        self.assertIn("collapsed_word_timestamps", types)
        self.assertIn("impossible_speech_rate", types)
        self.assertIn("high_needs_review_ratio", types)
        self.assertGreaterEqual(res["metrics"]["collapsed_words"], 3)
        self.assertEqual(res["metrics"]["needs_review_ratio"], 1.0)


if __name__ == "__main__":
    unittest.main()
