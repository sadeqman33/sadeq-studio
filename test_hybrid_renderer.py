"""End-to-end and unit tests for Sadeq Studio's Split-Plane Hybrid Compositor stack:
  - motion_math.py
  - procedural_assets.py
  - sprite_baker.cjs
  - hybrid_renderer.py (render_work, ensure_proxy, sample_footage_light, render_preflight_sheet)

Runs strictly inside tempfile.TemporaryDirectory with read-only synthetic source media.
"""
from __future__ import annotations

import json
import math
import subprocess
import tempfile
import time
import unittest
import wave
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageStat

import hybrid_renderer as hr
import motion_math as mm
import procedural_assets as pa


def _ffprobe_json(path: Path) -> dict:
    res = subprocess.run(
        ["ffprobe", "-v", "error", "-show_format", "-show_streams", "-of", "json", str(path)],
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    )
    return json.loads(res.stdout)


def _extract_frame(mp4_path: Path, t: float) -> Image.Image:
    res = subprocess.run(
        [
            "ffmpeg", "-nostdin", "-v", "error",
            "-ss", f"{t:.3f}",
            "-i", str(mp4_path),
            "-frames:v", "1",
            "-f", "image2pipe",
            "-vcodec", "png",
            "pipe:1",
        ],
        capture_output=True,
        check=True,
        timeout=20,
    )
    from io import BytesIO
    return Image.open(BytesIO(res.stdout)).convert("RGB")


def _make_synthetic_clip(
    out_path: Path,
    duration: float = 2.4,
    width: int = 1080,
    height: int = 1920,
    fps: int = 30,
    color_hex: str = "0x243347",
    tone_hz: int = 320,
) -> Path:
    """Create a real 1080x1920 30fps H.264 clip with rich visual pattern + stereo audio."""
    vf = (
        f"drawbox=x=0:y=0:w={width}:h={height}:color={color_hex}:t=fill,"
        f"drawbox=x=120:y=260:w={width - 240}:h=420:color=0xd6a56c@0.72:t=fill,"
        f"drawbox=x=200:y=980:w={width - 400}:h=540:color=0x3d5c78@0.85:t=fill,"
        f"noise=alls=6:allf=t"
    )
    cmd = [
        "ffmpeg", "-nostdin", "-v", "error", "-y",
        "-f", "lavfi", "-i", f"color=c={color_hex}:s={width}x{height}:d={duration:.3f}:r={fps}",
        "-f", "lavfi", "-i", f"sine=f={tone_hz}:r=48000:d={duration:.3f}",
        "-vf", vf,
        "-af", "aformat=channel_layouts=stereo,volume=-10dB",
        "-c:v", "h264_videotoolbox", "-b:v", "6M", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-ar", "48000", "-ac", "2",
        "-shortest",
        str(out_path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    if res.returncode != 0:
        # Software fallback just in case
        cmd[cmd.index("h264_videotoolbox")] = "libx264"
        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=60)
    return out_path


def _make_synthetic_matte(
    out_path: Path,
    duration: float = 2.4,
    width: int = 1080,
    height: int = 1920,
    fps: int = 30,
) -> Path:
    """Generate a centered bright-foreground grayscale person-silhouette matte MP4."""
    vf = (
        f"drawbox=x={width // 3}:y={height // 4}:w={width // 3}:h={height // 2}:color=white:t=fill,"
        f"gblur=sigma=3"
    )
    subprocess.run(
        [
            "ffmpeg", "-nostdin", "-v", "error", "-y",
            "-f", "lavfi", "-i", f"color=c=black:s={width}x{height}:d={duration:.3f}:r={fps}",
            "-vf", vf,
            "-c:v", "h264_videotoolbox", "-b:v", "3M", "-pix_fmt", "yuv420p",
            "-an", str(out_path),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        timeout=60,
    )
    return out_path


class TestMotionMath(unittest.TestCase):
    def test_damped_springs_and_analytical_derivative(self):
        # Verify presets + critically damped + overdamped against central finite difference
        cases = [
            ("editorial_settle", None, None),
            ("snappy_card", None, None),
            ("kinetic_pop", None, None),
            ("snappy_card", 22.0, 1.0),   # critically damped
            ("snappy_card", 20.0, 1.35),  # overdamped
        ]
        eps = 1e-5
        for preset, omega, zeta in cases:
            s0, v0 = mm.spring_eval(0.0, preset=preset, omega=omega, zeta=zeta)
            self.assertEqual(s0, 0.0)
            self.assertEqual(v0, 0.0)
            for t in (0.02, 0.07, 0.14, 0.25, 0.45):
                s_val, v_val = mm.spring_eval(t, preset=preset, omega=omega, zeta=zeta)
                s_lo = mm.spring_value(t - eps, preset=preset, omega=omega, zeta=zeta)
                s_hi = mm.spring_value(t + eps, preset=preset, omega=omega, zeta=zeta)
                num_deriv = (s_hi - s_lo) / (2.0 * eps)
                self.assertAlmostEqual(v_val, num_deriv, delta=1e-3, msg=f"Derivative mismatch for {preset} z={zeta} t={t}")
            s_end = mm.spring_value(2.5, preset=preset, omega=omega, zeta=zeta)
            self.assertAlmostEqual(s_end, 1.0, delta=1e-4)

        # Overshoot ordering: kinetic_pop > snappy_card > editorial_settle
        peak_editorial = max(mm.spring_value(i * 0.005, "editorial_settle") for i in range(120))
        peak_snappy = max(mm.spring_value(i * 0.005, "snappy_card") for i in range(120))
        peak_kinetic = max(mm.spring_value(i * 0.005, "kinetic_pop") for i in range(120))
        self.assertLess(peak_editorial, peak_snappy)
        self.assertLess(peak_snappy, peak_kinetic)
        self.assertGreater(peak_kinetic, 1.05)

    def test_asymmetric_cubic_bezier_and_envelope(self):
        # ExpoOut starts fast (high value at u=0.3); ExpoIn starts slow (low value at u=0.3)
        y_out = mm.cubic_bezier(0.3, *mm.EXPO_OUT)
        y_in = mm.cubic_bezier(0.3, *mm.EXPO_IN)
        self.assertGreater(y_out, 0.7)
        self.assertLess(y_in, 0.2)

        # Asymmetric exit is 40-50% faster than entrance
        exit_d = mm.asymmetric_exit_duration(0.26)
        self.assertGreaterEqual(exit_d, 0.11)
        self.assertLessEqual(exit_d, 0.16)

        # Envelope phases
        env_enter = mm.asymmetric_envelope(0.08, 2.0, enter_duration=0.26)
        self.assertEqual(env_enter["phase"], "enter")
        self.assertFalse(env_enter["settled"])

        env_hold = mm.asymmetric_envelope(1.0, 2.0, enter_duration=0.26)
        self.assertEqual(env_hold["phase"], "hold")
        self.assertTrue(env_hold["settled"])
        self.assertAlmostEqual(env_hold["alpha"], 1.0, delta=1e-4)

        env_exit_early = mm.asymmetric_envelope(1.94, 2.0, enter_duration=0.26)
        self.assertEqual(env_exit_early["phase"], "exit")
        self.assertFalse(env_exit_early["settled"])
        self.assertLess(env_exit_early["alpha"], 1.0)
        # ExpoIn accelerates sharply in the back half of the exit window
        env_exit_late = mm.asymmetric_envelope(1.98, 2.0, enter_duration=0.26)
        self.assertEqual(env_exit_late["phase"], "exit")
        self.assertLess(env_exit_late["alpha"], 0.65)
        self.assertLess(env_exit_late["alpha"], env_exit_early["alpha"])

    def test_handheld_drift_continuity_and_determinism(self):
        a = mm.drift_xy_rot(1.25, amp_pct=0.45, freq_hz=0.28, seed=7)
        b = mm.drift_xy_rot(1.25, amp_pct=0.45, freq_hz=0.28, seed=7)
        c = mm.drift_xy_rot(1.251, amp_pct=0.45, freq_hz=0.28, seed=7)
        d = mm.drift_xy_rot(1.25, amp_pct=0.45, freq_hz=0.28, seed=99)
        self.assertEqual(a, b)
        self.assertNotEqual(a, d)
        # Smooth continuity over 1ms
        self.assertLess(abs(a[0] - c[0]), 0.01)
        self.assertLess(abs(a[1] - c[1]), 0.01)
        # Bounded within amp_pct
        for k in range(200):
            dx, dy, rot = mm.drift_xy_rot(k * 0.07, amp_pct=0.45, freq_hz=0.28, seed=3)
            self.assertLessEqual(abs(dx), 0.46)
            self.assertLessEqual(abs(dy), 0.46)
            self.assertLessEqual(abs(rot), 0.20)

    def test_directional_motion_blur_pillow(self):
        sprite = Image.new("RGBA", (120, 120), (0, 0, 0, 0))
        ImageDraw.Draw(sprite).rectangle((50, 50, 70, 70), fill=(255, 220, 120, 255))

        # Below threshold: untouched object returned
        untouched = mm.directional_motion_blur(sprite, vx_px_s=50.0, vy_px_s=20.0, fps=30.0)
        self.assertIs(untouched, sprite)

        # High horizontal velocity: spreads X bounding box while preserving Y extent
        blurred = mm.directional_motion_blur(sprite, vx_px_s=1800.0, vy_px_s=0.0, fps=30.0, samples=5)
        self.assertIsInstance(blurred, Image.Image)
        orig_box = sprite.getbbox()
        blur_box = blurred.getbbox()
        self.assertIsNotNone(blur_box)
        assert orig_box and blur_box
        self.assertGreater(blur_box[2] - blur_box[0], orig_box[2] - orig_box[0])
        self.assertEqual(blur_box[3] - blur_box[1], orig_box[3] - orig_box[1])

        # Expand mode returns (img, pad_x, pad_y)
        exp_img, pad_x, pad_y = mm.directional_motion_blur(
            sprite, vx_px_s=0.0, vy_px_s=1600.0, fps=30.0, samples=5, expand=True
        )
        self.assertGreater(pad_y, 0)
        self.assertGreater(exp_img.height, sprite.height)


class TestProceduralAssets(unittest.TestCase):
    def test_grain_plate_light_leak_and_sfx_kit(self):
        with tempfile.TemporaryDirectory(prefix="sadeq-assets-test-") as td:
            data_dir = Path(td)

            # 1. Looping clumped 35mm grain plate
            grain1 = pa.ensure_grain_plate(data_dir, width=540, height=960, duration=1.0, fps=30)
            self.assertTrue(grain1.is_file())
            self.assertIn(".render-cache/assets/grain", str(grain1))
            meta_g = _ffprobe_json(grain1)
            vg = next(s for s in meta_g["streams"] if s["codec_type"] == "video")
            self.assertEqual((int(vg["width"]), int(vg["height"])), (540, 960))
            # Cache hit check
            t0 = time.monotonic()
            grain2 = pa.ensure_grain_plate(data_dir, width=540, height=960, duration=1.0, fps=30)
            self.assertEqual(grain1, grain2)
            self.assertLess(time.monotonic() - t0, 0.05)

            # 2. Warm optical amber/gold light leak (screen-blend ready)
            leak = pa.ensure_light_leak(data_dir, width=540, height=960, duration=0.4, fps=30)
            self.assertTrue(leak.is_file())
            f_start = _extract_frame(leak, 0.0)
            f_mid = _extract_frame(leak, 0.16)
            start_mean = sum(ImageStat.Stat(f_start).mean) / 3.0
            mid_r, mid_g, mid_b = ImageStat.Stat(f_mid).mean
            self.assertLess(start_mean, 8.0, "Light leak should start near black for screen blend")
            self.assertGreater(mid_r, 35.0, "Light leak peak should have strong warm red/amber glow")
            self.assertGreater(mid_r, mid_b, "Light leak should be warm amber/gold (R > B)")

            # 3. Clean 48kHz stereo WAV SFX kit
            kit = pa.ensure_sfx_kit(data_dir)
            self.assertEqual(set(kit.keys()), set(pa.SFX_NAMES))
            for name, wav_path in kit.items():
                self.assertTrue(wav_path.is_file(), f"Missing {name}")
                with wave.open(str(wav_path), "rb") as wf:
                    self.assertEqual(wf.getnchannels(), 2)
                    self.assertEqual(wf.getsampwidth(), 2)
                    self.assertEqual(wf.getframerate(), 48000)
                    self.assertGreater(wf.getnframes(), 1000)
            self.assertEqual(pa.resolve_sfx_path("riser_subtle", data_dir), kit["riser_soft"])
            self.assertEqual(pa.resolve_sfx_path("whoosh", data_dir), kit["whoosh_soft"])


class TestHybridRendererEndToEnd(unittest.TestCase):
    def test_proxy_light_sampler_full_reel_and_preflight(self):
        with tempfile.TemporaryDirectory(prefix="sadeq-hybrid-e2e-") as td:
            root = Path(td)
            data_dir = root / "data"
            data_dir.mkdir()

            # Build real synthetic 1080x1920 30fps clips + matte + music bed
            clip1 = _make_synthetic_clip(root / "clip1.mp4", duration=2.4, color_hex="0x213044", tone_hz=310)
            clip2 = _make_synthetic_clip(root / "clip2.mp4", duration=2.2, color_hex="0x382622", tone_hz=390)
            matte1 = _make_synthetic_matte(root / "matte1.mp4", duration=2.4)
            # Subtle background music bed WAV (48kHz stereo soft warm chord)
            music_wav = root / "music.wav"
            subprocess.run(
                [
                    "ffmpeg", "-nostdin", "-v", "error", "-y",
                    "-f", "lavfi", "-i", "sine=f=196:r=48000:d=5.0",
                    "-af", "aformat=channel_layouts=stereo,volume=-12dB",
                    str(music_wav),
                ],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                timeout=30,
            )

            sig1_before = (clip1.stat().st_size, clip1.stat().st_mtime_ns)
            sig2_before = (clip2.stat().st_size, clip2.stat().st_mtime_ns)

            # 1. Short-GOP VideoToolbox proxy
            proxy_path = hr.ensure_proxy(clip1, data_dir, max_dim=720)
            self.assertTrue(proxy_path.is_file())
            self.assertIn(".render-cache/proxies", str(proxy_path))
            p_meta = hr.probe_media(proxy_path)
            self.assertEqual(p_meta["height"], 720)
            self.assertEqual(p_meta["width"], 404)

            # 2. Footage light-point sampler
            light = hr.sample_footage_light(clip1, t=0.5)
            self.assertEqual(len(light["p5_black_rgb"]), 3)
            self.assertEqual(len(light["p95_white_rgb"]), 3)
            self.assertTrue(light["graphic_white_hex"].startswith("#"))
            self.assertTrue(light["graphic_black_hex"].startswith("#"))

            # 3. Full Timeline v2 Arabic+English reel specification
            work_spec = {
                "assets": [
                    {"id": "a1", "path": str(clip1)},
                    {"id": "a2", "path": str(clip2)},
                ],
                "timeline": [
                    {
                        "id": "c1",
                        "asset": "a1",
                        "start": 0.0,
                        "end": 2.2,
                        "camera": {"mode": "pushIn", "scale": 1.10, "anchorX": 0.5, "anchorY": 0.34, "driftAmp": 0.0035},
                        "transitionOut": {"preset": "lightLeak", "duration": 0.4, "sfx": "whoosh_soft"},
                    },
                    {
                        "id": "c2",
                        "asset": "a2",
                        "start": 0.0,
                        "end": 2.0,
                        "audioLeadMs": 180,
                        "camera": {"mode": "punchIn", "scale": 1.14, "anchorX": 0.5, "anchorY": 0.35},
                    },
                ],
                "caption_track": {
                    "enabled": True,
                    "theme": "one_loud_word",
                    "font": "Alexandria",
                    "emphasisFont": "Alexandria",
                    "fontSize": 56,
                    "y": 64,
                    "maxWidthPct": 78,
                    "emphasisColor": "#F0B96B",
                    "phrases": [
                        {
                            "id": "p1",
                            "start": 0.15,
                            "end": 1.75,
                            "text": "يصرفون 80% على فيديو واحد",
                            "words": [
                                {"text": "يصرفون", "start": 0.15, "end": 0.55},
                                {"text": "80%", "start": 0.55, "end": 0.95, "emphasis": True},
                                {"text": "على", "start": 0.95, "end": 1.20},
                                {"text": "فيديو", "start": 1.20, "end": 1.48},
                                {"text": "واحد", "start": 1.48, "end": 1.75},
                            ],
                        },
                        {
                            "id": "p2",
                            "start": 2.05,
                            "end": 3.55,
                            "text": "خوارزمية Meta تريد تنوع بصري",
                            "words": [
                                {"text": "خوارزمية", "start": 2.05, "end": 2.45},
                                {"text": "Meta", "start": 2.45, "end": 2.80, "emphasis": True},
                                {"text": "تريد", "start": 2.80, "end": 3.05},
                                {"text": "تنوع", "start": 3.05, "end": 3.30, "emphasis": True},
                                {"text": "بصري", "start": 3.30, "end": 3.55},
                            ],
                        },
                    ],
                },
                "layers": [
                    {
                        "id": "depth_hook",
                        "type": "depthTitle",
                        "zPlane": "behind_subject",
                        "start": 0.05,
                        "end": 1.45,
                        "x": 50,
                        "y": 24,
                        "kicker": "إعلانات ميتا",
                        "headline": "ليش إعلانك يوقف؟",
                        "fontSize": 116,
                        "spring": "editorial_settle",
                    },
                    {
                        "id": "kpi_glass",
                        "type": "glassStat",
                        "start": 0.45,
                        "end": 1.95,
                        "x": 50,
                        "y": 38,
                        "width": 62,
                        "value": "80%",
                        "delta": "+14%",
                        "label": "من الميزانية تروح على إعلان واحد",
                        "spring": "snappy_card",
                        "directionalBlur": True,
                        "sfx": "tick_muted",
                    },
                    {
                        "id": "callout_main",
                        "type": "calloutFrame",
                        "start": 2.15,
                        "end": 3.65,
                        "x": 50,
                        "y": 34,
                        "width": 74,
                        "kicker": "التنوع البصري",
                        "title": "خطة 3 زوايا مختلفة",
                        "bullets": ["هوك مختلف", "إيقاع طبيعي", "بدون شكل AI"],
                        "spring": "snappy_card",
                        "directionalBlur": True,
                    },
                ],
                "audio_tracks": {
                    "music": {"path": str(music_wav), "volumeDb": -14.0, "fadeIn": 0.25, "fadeOut": 0.35},
                    "sfx": [
                        {"id": "sfx_hook", "preset": "thump_soft", "at": 0.08, "volumeDb": -19.0},
                    ],
                },
                "film_finish": {
                    "matchWhiteBalance": True,
                    "grainOpacity": 0.18,
                    "halationOpacity": 0.14,
                    "vignetteStrength": 0.20,
                },
            }

            # Render full 1080x1920 30fps MP4 with behind-subject matte + frosted glass + grain + audio!
            out_mp4 = root / "final_reel.mp4"
            progress_events = []
            result = hr.render_work(
                work_spec,
                out_mp4,
                width=1080,
                height=1920,
                fps=30,
                data_dir=data_dir,
                vision_matte_fn=lambda _info: matte1,
                progress_cb=progress_events.append,
            )

            print(
                f"\n[BENCHMARK] render_work 1080x1920@30fps ({result['duration']:.2f}s reel): "
                f"total={result['elapsed_sec']:.2f}s "
                f"(probe={result['timings']['probe_sec']:.2f}s, "
                f"bake={result['timings']['bake_sec']:.2f}s, "
                f"render={result['timings']['render_sec']:.2f}s) | "
                f"steady_cache={result['steady_cache_hits']}/{result['steady_cache_hits'] + result['steady_cache_misses']} "
                f"codec={result['codec']}"
            )

            self.assertTrue(out_mp4.is_file())
            self.assertGreater(out_mp4.stat().st_size, 50_000)
            self.assertTrue(result["glass_enabled"])
            self.assertTrue(result["depth_enabled"])
            self.assertTrue(result["audio_enabled"])
            self.assertGreater(result["steady_cache_hits"], 0)
            self.assertGreater(len(progress_events), 2)

            # Verify output MP4 streams via ffprobe
            probe = _ffprobe_json(out_mp4)
            v_stream = next((s for s in probe["streams"] if s["codec_type"] == "video"), None)
            a_stream = next((s for s in probe["streams"] if s["codec_type"] == "audio"), None)
            self.assertIsNotNone(v_stream)
            self.assertIsNotNone(a_stream)
            assert v_stream and a_stream
            self.assertEqual((int(v_stream["width"]), int(v_stream["height"])), (1080, 1920))
            self.assertEqual(int(a_stream["sample_rate"]), 48000)
            self.assertEqual(int(a_stream["channels"]), 2)
            out_dur = float(probe["format"]["duration"])
            self.assertAlmostEqual(out_dur, 3.8, delta=0.25)

            # Verify rendered frames are non-blank and visually distinct across clips/cards
            f_card1 = _extract_frame(out_mp4, 1.0)
            f_card2 = _extract_frame(out_mp4, 2.8)
            self.assertGreater(sum(ImageStat.Stat(f_card1).mean), 40.0)
            self.assertGreater(sum(ImageStat.Stat(f_card2).mean), 40.0)
            diff_mean = sum(ImageStat.Stat(ImageChops.difference(f_card1, f_card2)).mean) / 3.0
            self.assertGreater(diff_mean, 8.0, "Clip 1 and Clip 2 frames must differ visually")

            # Verify source media remained strictly read-only
            self.assertEqual((clip1.stat().st_size, clip1.stat().st_mtime_ns), sig1_before)
            self.assertEqual((clip2.stat().st_size, clip2.stat().st_mtime_ns), sig2_before)

            # 4. <2-3s Visual Preflight Contact Sheet
            out_sheet = root / "preflight.png"
            pre = hr.render_preflight_sheet(
                work_spec,
                out_sheet,
                width=1080,
                height=1920,
                data_dir=data_dir,
            )
            print(
                f"[BENCHMARK] render_preflight_sheet ({pre['tile_count']} tiles, {pre['width']}x{pre['height']}): "
                f"elapsed={pre['elapsed_sec']:.2f}s"
            )
            self.assertTrue(out_sheet.is_file())
            sheet_im = Image.open(out_sheet)
            self.assertEqual(sheet_im.size, (pre["width"], pre["height"]))
            self.assertGreaterEqual(pre["tile_count"], 4)
            self.assertGreater(sum(ImageStat.Stat(sheet_im.convert("RGB")).mean), 30.0)
            self.assertLess(pre["elapsed_sec"], 6.0, "Preflight contact sheet should be fast (<2-3s typical)")

    def test_all_card_types_and_legacy_v1_compat(self):
        """Verify all 9 structured card types bake cleanly and legacy v1 dicts render end-to-end."""
        with tempfile.TemporaryDirectory(prefix="sadeq-cards-v1-") as td:
            root = Path(td)
            data_dir = root / "data"
            data_dir.mkdir()
            clip = _make_synthetic_clip(root / "legacy.mp4", duration=1.5, width=720, height=1280, fps=30)

            # Bake all 9 structured card types in a single batch via sprite_baker.cjs
            all_cards = [
                {"id": "c_callout", "type": "calloutFrame", "kicker": "نقطة مهمة", "title": "التنوع البصري", "bullets": ["هوك قوي", "صوت صافي"]},
                {"id": "c_stat", "type": "glassStat", "value": "9/10", "delta": "+32%", "label": "معدل المشاهدة الكاملة"},
                {"id": "c_check", "type": "rtlChecklist", "title": "قائمة الفحص", "items": ["الإضاءة", "الخط العربي", "الإيقاع"]},
                {"id": "c_lower", "type": "lowerThird", "name": "صادق عمار", "role": "مؤسس Sadeq Studio"},
                {"id": "c_tag", "type": "stackTag", "tags": ["إعلانات", "Meta Ads", "AI"]},
                {"id": "c_prog", "type": "progressBar", "label": "تقدم الحملة", "progress": 78},
                {"id": "c_depth", "type": "depthTitle", "kicker": "الخطوة 1", "headline": "سر الانتشار"},
                {"id": "c_arch", "type": "glassArch", "title": "تفاصيل التجربة", "width": 70},
                {"id": "c_quote", "type": "paperQuote", "quote": "الإعلان الناجح ينشاف كأنه قصة حقيقية", "author": "صادق"},
            ]
            baked = hr._bake_sprites(all_cards, 1080, 1920, "", None, root / "bake_all", dpr=1)
            self.assertEqual(len(baked), 9)
            for card in all_cards:
                info = baked[card["id"]]
                self.assertTrue(Path(info["path"]).is_file())
                im = Image.open(info["path"]).convert("RGBA")
                self.assertGreater(ImageStat.Stat(im.getchannel("A")).mean[0], 5.0)
            # Glass cards must emit pixel-aligned 1-channel masks
            for glass_id in ("c_stat", "c_check", "c_lower", "c_arch"):
                self.assertTrue(baked[glass_id].get("maskPath"), f"{glass_id} should have maskPath")
                self.assertTrue(Path(baked[glass_id]["maskPath"]).is_file())

            # Legacy v1 work spec with clip text + karaoke layer
            legacy_spec = {
                "assets": [{"id": "v1", "path": str(clip)}],
                "timeline": [
                    {"asset": "v1", "start": 0.0, "end": 1.2, "text": "تجربة سريعة", "textStart": 0.0, "textEnd": 0.6, "textY": 30}
                ],
                "layers": [
                    {
                        "id": "abcdef12",
                        "type": "text",
                        "text": "أهلاً شباب",
                        "start": 0.4,
                        "end": 1.15,
                        "x": 50,
                        "y": 65,
                        "width": 70,
                        "fontSize": 60,
                        "font": "Alexandria",
                        "color": "#ffffff",
                        "highlightColor": "#B8EBFF",
                        "bankMotion": "riseUp",
                        "karaoke": [
                            {"text": "أهلاً", "start": 0.45, "end": 0.78},
                            {"text": "شباب", "start": 0.78, "end": 1.10},
                        ],
                    }
                ],
            }
            out_legacy = root / "legacy_out.mp4"
            res = hr.render_work(legacy_spec, out_legacy, width=720, height=1280, fps=30, data_dir=data_dir)
            self.assertTrue(out_legacy.is_file())
            self.assertGreater(out_legacy.stat().st_size, 15_000)
            self.assertAlmostEqual(res["duration"], 1.2, delta=0.1)

            # V2 B-roll cutaway + rounded PiP + rackFocus transition smoke check
            broll = _make_synthetic_clip(root / "broll.mp4", duration=1.2, width=720, height=1280, fps=30, color_hex="0x4f3524")
            v2_spec = {
                "assets": [
                    {"id": "a1", "path": str(clip)},
                    {"id": "b1", "path": str(broll)},
                ],
                "timeline": [
                    {"asset": "a1", "start": 0.0, "end": 0.9, "transitionOut": {"preset": "rackFocus", "duration": 0.25}},
                    {"asset": "a1", "start": 0.3, "end": 1.2},
                ],
                "v2_clips": [
                    {"id": "pip1", "asset": "b1", "start": 0.0, "duration": 0.6, "at": 0.2, "mode": "pip", "pipRect": {"x": 60, "y": 14, "w": 34, "h": 28}},
                    {"id": "cut1", "asset": "b1", "start": 0.2, "duration": 0.4, "at": 0.95, "mode": "cutaway"},
                ],
            }
            out_v2 = root / "v2_pip_out.mp4"
            res_v2 = hr.render_work(v2_spec, out_v2, width=720, height=1280, fps=30, data_dir=data_dir)
            self.assertTrue(out_v2.is_file())
            self.assertGreater(out_v2.stat().st_size, 15_000)
            self.assertAlmostEqual(res_v2["duration"], 1.55, delta=0.12)


if __name__ == "__main__":
    unittest.main()
