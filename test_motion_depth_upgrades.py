"""Comprehensive unit and end-to-end tests for Sadeq Studio's Motion Craft & Depth Visual Upgrades:
  - Disney motion primitives (`DISNEY_CURVES`, `anticipation_ease`, `squash_stretch`,
    `follow_through`, `arc_position`, `stagger_delays`)
  - Velocity-driven SFX planning (`plan_velocity_sfx`) & optical rack-focus (`depth_blur_sigma`)
  - Native Swift Apple Vision compile (0 warnings), hair-edge decontamination, & `detect_head_box()`
  - Smart Arabic Kashida head-gap (`applyArabicHeadGap`) + `hairlineFrame` & `deviceMockup` cards
  - End-to-end `hybrid_renderer.render_work()` & `render_preflight_sheet()` integration

Runs strictly inside tempfile.TemporaryDirectory with read-only synthetic source media.
"""
from __future__ import annotations

import hashlib
import json
import math
import shutil
import subprocess
import tempfile
import unittest
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageStat

import hybrid_renderer as hr
import motion_math as mm
import vision_cutout as vc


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
    return Image.open(BytesIO(res.stdout)).convert("RGB")


def _make_synthetic_clip(
    out_path: Path,
    duration: float = 2.0,
    width: int = 720,
    height: int = 1280,
    fps: int = 30,
    color_hex: str = "0x243447",
    tone_hz: int = 300,
) -> Path:
    vf = (
        f"drawbox=x=0:y=0:w={width}:h={height}:color={color_hex}:t=fill,"
        f"drawbox=x={width // 6}:y={height // 6}:w={width * 2 // 3}:h={height // 4}:color=0xd8a66a@0.75:t=fill,"
        f"drawbox=x={width // 5}:y={height // 2}:w={width * 3 // 5}:h={height // 3}:color=0x3f617e@0.85:t=fill"
    )
    cmd = [
        "ffmpeg", "-nostdin", "-v", "error", "-y",
        "-f", "lavfi", "-i", f"color=c={color_hex}:s={width}x{height}:d={duration:.3f}:r={fps}",
        "-f", "lavfi", "-i", f"sine=f={tone_hz}:r=48000:d={duration:.3f}",
        "-vf", vf,
        "-af", "aformat=channel_layouts=stereo,volume=-12dB",
        "-c:v", "h264_videotoolbox", "-b:v", "4M", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-ar", "48000", "-ac", "2",
        "-shortest",
        str(out_path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    if res.returncode != 0:
        cmd[cmd.index("h264_videotoolbox")] = "libx264"
        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=60)
    return out_path


def _make_synthetic_matte(
    out_path: Path,
    duration: float = 2.0,
    width: int = 720,
    height: int = 1280,
    fps: int = 30,
) -> Path:
    vf = (
        f"drawbox=x={width // 3}:y={height // 5}:w={width // 3}:h={height * 3 // 5}:color=white:t=fill,"
        f"gblur=sigma=3"
    )
    subprocess.run(
        [
            "ffmpeg", "-nostdin", "-v", "error", "-y",
            "-f", "lavfi", "-i", f"color=c=black:s={width}x{height}:d={duration:.3f}:r={fps}",
            "-vf", vf,
            "-c:v", "h264_videotoolbox", "-b:v", "2M", "-pix_fmt", "yuv420p",
            "-an", str(out_path),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        timeout=60,
    )
    return out_path


class TestDisneyMotionAndVelocitySfx(unittest.TestCase):
    def test_disney_curves_semantic_definitions_and_evaluation(self):
        for name in ("enter", "exit", "move", "settle"):
            self.assertIn(name, mm.DISNEY_CURVES)
            v0, _ = mm.eval_disney_curve(name, 0.0)
            v1, _ = mm.eval_disney_curve(name, 1.0)
            self.assertEqual(v0, 0.0)
            self.assertEqual(v1, 1.0)

        # Enter (ExpoOut) is front-loaded; exit (ExpoIn) is back-loaded & 40-50% faster
        v_enter_30, _ = mm.eval_disney_curve("enter", 0.30)
        v_exit_30, _ = mm.eval_disney_curve("exit", 0.30)
        self.assertGreater(v_enter_30, 0.70)
        self.assertLess(v_exit_30, 0.20)
        self.assertLess(mm.DISNEY_CURVES["exit"]["default_duration"], mm.DISNEY_CURVES["enter"]["default_duration"] * 0.60)

        # Move (InOutQuart) is a symmetric S-curve passing cleanly through (0.5, 0.5)
        v_move_mid, dv_move_mid = mm.eval_disney_curve("move", 0.50)
        v_move_15, _ = mm.eval_disney_curve("move", 0.15)
        v_move_85, _ = mm.eval_disney_curve("move", 0.85)
        self.assertAlmostEqual(v_move_mid, 0.5, delta=1e-3)
        self.assertGreater(dv_move_mid, 1.5)
        self.assertAlmostEqual(v_move_15 + v_move_85, 1.0, delta=1e-3)

        # Settle uses high-damping editorial_settle with restrained overshoot (< 1.5%)
        samples = [mm.eval_disney_curve("settle", i / 100.0)[0] for i in range(101)]
        self.assertLess(max(samples), 1.02)

    def test_anticipation_ease_pullback_and_zero_discontinuity(self):
        self.assertEqual(mm.anticipation_ease(0.0, pullback=0.10), 0.0)
        self.assertEqual(mm.anticipation_ease(1.0, pullback=0.10), 1.0)
        self.assertEqual(mm.anticipation_ease(-0.2, pullback=0.10), 0.0)
        self.assertEqual(mm.anticipation_ease(1.3, pullback=0.10), 1.0)

        # Zero discontinuity at endpoints and across the entire [0, 1] curve
        self.assertLess(abs(mm.anticipation_ease(1e-4, pullback=0.10)), 1e-4)
        self.assertLess(abs(mm.anticipation_ease(1.0 - 1e-4, pullback=0.10) - 1.0), 1e-3)

        vals = [mm.anticipation_ease(i / 400.0, pullback=0.10) for i in range(401)]
        # Must perform brief negative counter-movement near -pullback before launching
        self.assertLess(min(vals), -0.095)
        self.assertGreaterEqual(min(vals), -0.101)
        max_step = max(abs(vals[i + 1] - vals[i]) for i in range(len(vals) - 1))
        self.assertLess(max_step, 0.025, "anticipation_ease must be smooth with no jumps")

    def test_squash_stretch_strict_volume_preservation(self):
        self.assertEqual(mm.squash_stretch(0.0, max_amount=0.12), (1.0, 1.0))

        for axis in ("y", "x"):
            for vel in (-3.0, -1.0, -0.6, -0.15, 0.0, 0.2, 0.55, 1.0, 2.8):
                sx, sy = mm.squash_stretch(vel, max_amount=0.12, axis=axis)
                self.assertAlmostEqual(sx * sy, 1.0, places=12, msg=f"Volume drift for vel={vel}, axis={axis}")
                self.assertLessEqual(max(sx, sy), 1.1200001)
                self.assertGreaterEqual(min(sx, sy), (1.0 / 1.12) - 1e-9)

        sx_y, sy_y = mm.squash_stretch(1.0, max_amount=0.12, axis="y")
        self.assertGreater(sy_y, 1.0)
        self.assertLess(sx_y, 1.0)
        sx_x, sy_x = mm.squash_stretch(1.0, max_amount=0.12, axis="x")
        self.assertGreater(sx_x, 1.0)
        self.assertLess(sy_x, 1.0)

    def test_follow_through_delay_and_settle(self):
        self.assertEqual(mm.follow_through(0.0, 0.30, lag_sec=0.06), 0.0)
        self.assertEqual(mm.follow_through(0.059, 0.30, lag_sec=0.06), 0.0)
        primary = mm.follow_through(0.12, 0.30, lag_sec=0.0, preset="snappy_card")
        trailing = mm.follow_through(0.12, 0.30, lag_sec=0.06, preset="snappy_card")
        self.assertGreater(trailing, 0.0)
        self.assertLess(trailing, primary)
        self.assertAlmostEqual(mm.follow_through(1.5, 0.30, lag_sec=0.06, preset="snappy_card"), 1.0, delta=1e-3)
        self.assertAlmostEqual(mm.follow_through(1.0, 0.30, lag_sec=0.06, preset="enter"), 1.0, delta=1e-4)

    def test_arc_position_trajectory(self):
        self.assertEqual(mm.arc_position(100.0, 200.0, 500.0, 200.0, 0.0, arc_px=24.0), (100.0, 200.0))
        self.assertEqual(mm.arc_position(100.0, 200.0, 500.0, 200.0, 1.0, arc_px=24.0), (500.0, 200.0))
        mx, my = mm.arc_position(100.0, 200.0, 500.0, 200.0, 0.5, arc_px=24.0)
        self.assertAlmostEqual(mx, 300.0, delta=1e-6)
        self.assertAlmostEqual(my, 176.0, delta=1e-6)  # lifts upward by exactly 24px
        lx, ly = mm.arc_position(10.0, 20.0, 110.0, 220.0, 0.5, arc_px=0.0)
        self.assertAlmostEqual(lx, 60.0, delta=1e-6)
        self.assertAlmostEqual(ly, 120.0, delta=1e-6)

    def test_stagger_delays_budget_cap(self):
        self.assertEqual(mm.stagger_delays(0), [])
        self.assertEqual(mm.stagger_delays(1), [0.0])

        d3 = mm.stagger_delays(3, per_item_sec=0.08, max_total_sec=0.45)
        self.assertEqual(d3, [0.0, 0.08, 0.16])

        # Many items must compress step so total span NEVER exceeds max_total_sec=0.45
        for n in (7, 10, 25, 100):
            delays = mm.stagger_delays(n, per_item_sec=0.08, max_total_sec=0.45)
            self.assertEqual(len(delays), n)
            self.assertEqual(delays[0], 0.0)
            self.assertLessEqual(delays[-1], 0.45)
            self.assertAlmostEqual(delays[-1], 0.45, delta=1e-5)
            for a, b in zip(delays, delays[1:]):
                self.assertLessEqual(a, b)

    def test_plan_velocity_sfx_cooldown_dbfs_and_pitch_determinism(self):
        events = [
            {"id": "slow_drift", "at": 0.10, "speed": 180.0, "kind": "slide"},      # below min_speed -> skip
            {"id": "pop_1", "at": 0.50, "speed": 620.0, "kind": "pop"},             # -> tick_muted
            {"id": "spam_too_close", "at": 0.72, "speed": 1500.0, "kind": "whip"},  # within 0.65s cooldown -> skip
            {"id": "whip_1", "at": 1.30, "speed": 1850.0, "kind": "whipLeft"},      # -> whoosh_soft
            {"id": "near_explicit", "at": 2.40, "speed": 1400.0, "kind": "slide"},  # blocked by existing_times=[2.5]
            {"id": "card_2", "at": 3.40, "travel_px": 140.0, "duration": 0.24, "spring": "snappy_card", "kind": "slide"},
        ]
        res1 = mm.plan_velocity_sfx(events, min_speed=450.0, cooldown_sec=0.65, existing_times=[2.50])
        res2 = mm.plan_velocity_sfx(events, min_speed=450.0, cooldown_sec=0.65, existing_times=[2.50])
        self.assertEqual(res1, res2, "Velocity SFX planning must be deterministic")

        self.assertEqual(len(res1), 3)
        self.assertEqual(res1[0]["preset"], "tick_muted")
        self.assertEqual(res1[1]["preset"], "whoosh_soft")
        self.assertEqual(res1[2]["preset"], "whoosh_soft")

        # Strict dBFS bounds [-24.0, -17.0], pitch variance +/-4%, and cooldown >= 0.65s
        for item in res1:
            self.assertGreaterEqual(item["volumeDb"], -24.0)
            self.assertLessEqual(item["volumeDb"], -17.0)
            self.assertGreaterEqual(item["pitchRatio"], 0.96)
            self.assertLessEqual(item["pitchRatio"], 1.04)
            self.assertLessEqual(abs(item["pitchVariance"]), 0.04)
        self.assertGreater(res1[1]["volumeDb"], res1[0]["volumeDb"])
        for a, b in zip(res1, res1[1:]):
            self.assertGreaterEqual(b["at"] - a["at"], 0.65 - 1e-6)
        for item in res1:
            self.assertGreaterEqual(abs(item["at"] - 2.50), 0.65 - 1e-6)

    def test_depth_blur_sigma_and_focus_pull(self):
        for plane in ("behind_subject", "subject", "foreground"):
            self.assertEqual(mm.depth_blur_sigma(plane, plane, max_sigma=10.0), 0.0)

        self.assertAlmostEqual(mm.depth_blur_sigma("behind_subject", "subject", max_sigma=10.0), 5.0, delta=1e-4)
        self.assertAlmostEqual(mm.depth_blur_sigma("foreground", "subject", max_sigma=10.0), 5.0, delta=1e-4)
        self.assertAlmostEqual(mm.depth_blur_sigma("behind_subject", "foreground", max_sigma=10.0), 10.0, delta=1e-4)
        self.assertAlmostEqual(mm.depth_blur_sigma("foreground", "behind_subject", max_sigma=10.0), 10.0, delta=1e-4)

        # Continuous rack-focus transition from behind_subject -> foreground
        prev_fg = 1e9
        prev_bg = -1.0
        for step in range(11):
            focus_pos = mm.interpolate_focus_plane("behind_subject", "foreground", step / 10.0)
            sig_fg = mm.depth_blur_sigma("foreground", focus_pos, max_sigma=10.0)
            sig_bg = mm.depth_blur_sigma("behind_subject", focus_pos, max_sigma=10.0)
            self.assertLessEqual(sig_fg, prev_fg + 1e-6)
            self.assertGreaterEqual(sig_bg, prev_bg - 1e-6)
            prev_fg, prev_bg = sig_fg, sig_bg
        self.assertEqual(prev_fg, 0.0)
        self.assertEqual(prev_bg, 10.0)


@unittest.skipUnless(
    vc.is_available() and shutil.which("ffmpeg") and shutil.which("ffprobe"),
    "macOS Apple Vision + swiftc + ffmpeg/ffprobe required",
)
class TestVisionCutoutUpgrades(unittest.TestCase):
    def test_swift_zero_warnings_decontamination_and_head_box_detection(self):
        with tempfile.TemporaryDirectory(prefix="sadeq-vc-up-") as td:
            root = Path(td)
            data_dir = root / "data"
            src_dir = root / "source"
            src_dir.mkdir(parents=True, exist_ok=True)

            # 1. Verify swiftc -O compiles with strictly 0 warnings
            tmp_bin = root / "vision_cutout_check"
            proc = subprocess.run(
                ["swiftc", "-O", str(vc.swift_source_path()), "-o", str(tmp_bin)],
                capture_output=True,
                text=True,
                timeout=120,
            )
            self.assertEqual(proc.returncode, 0, f"swiftc failed:\n{proc.stderr}")
            self.assertEqual(proc.stderr.strip(), "", f"Expected 0 swiftc warnings, got:\n{proc.stderr}")
            self.assertTrue(tmp_bin.is_file())

            # 2. Synthetic portrait clip (source strictly read-only)
            src = _make_synthetic_clip(src_dir / "clip_portrait.mp4", duration=1.0, width=540, height=960, fps=30)
            sha_before = hashlib.sha256(src.read_bytes()).hexdigest()

            # 3. Decontaminate=True (default) vs Decontaminate=False produce distinct cached mattes + head_box
            res_on = vc.generate_alpha_matte(
                src, start=0.0, end=0.8, data_dir=data_dir,
                width=540, height=960, fps=15, quality="balanced", decontaminate=True,
            )
            res_off = vc.generate_alpha_matte(
                src, start=0.0, end=0.8, data_dir=data_dir,
                width=540, height=960, fps=15, quality="balanced", decontaminate=False,
            )
            self.assertTrue(res_on["decontaminate"])
            self.assertFalse(res_off["decontaminate"])
            self.assertNotEqual(res_on["matte_path"], res_off["matte_path"])
            self.assertTrue(Path(res_on["matte_path"]).is_file())
            self.assertTrue(Path(res_off["matte_path"]).is_file())
            self.assertIn("head_box", res_on)
            for key in ("detected", "cx", "cy", "width", "height", "left_x", "right_x", "top_y", "bottom_y", "sample_count"):
                self.assertIn(key, res_on["head_box"])

            # 4. Standalone detect_head_box() + caching strictly inside <data_dir>/.render-cache/vision-mattes/
            hb1 = vc.detect_head_box(src, start=0.0, end=1.0, data_dir=data_dir, sample_fps=2.0)
            self.assertFalse(hb1["cached"])
            self.assertIsInstance(hb1["detected"], bool)
            self.assertGreaterEqual(hb1["sample_count"], 1)
            for coord_key in ("cx", "cy", "width", "height", "left_x", "right_x", "top_y", "bottom_y"):
                self.assertGreaterEqual(hb1[coord_key], 0.0)
                self.assertLessEqual(hb1[coord_key], 1.0)
            self.assertLessEqual(hb1["left_x"], hb1["right_x"])
            self.assertLessEqual(hb1["top_y"], hb1["bottom_y"])

            head_caches = list((data_dir / ".render-cache" / "vision-mattes").glob("headbox-*.json"))
            self.assertTrue(head_caches, "Head box cache must persist under <data_dir>/.render-cache/vision-mattes/")

            hb2 = vc.detect_head_box(src, start=0.0, end=1.0, data_dir=data_dir, sample_fps=2.0)
            self.assertTrue(hb2["cached"])
            self.assertEqual(hb2["sample_count"], hb1["sample_count"])

            # Source video untouched
            self.assertEqual(hashlib.sha256(src.read_bytes()).hexdigest(), sha_before)


class TestArabicKashidaHeadGapAndNewCards(unittest.TestCase):
    def test_arabic_kashida_head_gap_joining_rules_in_node(self):
        node_script = r"""
const assert = require('assert');
const sb = require('./sprite_baker.cjs');

const headBox = {
  detected: true,
  cx: 0.50,
  cy: 0.28,
  width: 0.24,
  height: 0.26,
  left_x: 0.38,
  right_x: 0.62,
  top_y: 0.15,
  bottom_y: 0.41,
};
const layerBox = { x: 50, y: 24, width: 92, canvasW: 1080, fontSize: 124 };

// 1. Valid dual-joining words MUST receive clean Kashida (U+0640) without losing letters
for (const word of ['الاحتراف', 'مستقبلك']) {
  const res = sb.applyArabicHeadGap(word, headBox, layerBox);
  assert.strictEqual(res.applied, true, `Expected head-gap applied for ${word}`);
  assert.strictEqual(res.mode, 'kashida', `Expected kashida mode for ${word}`);
  assert.ok(res.kashidaCount >= 2, `Expected >=2 kashidas for ${word}`);
  assert.ok(res.text.includes('\u0640'), `Expected U+0640 in ${res.text}`);
  // Removing Kashida restores exact original word
  assert.strictEqual(res.text.replace(/\u0640/g, ''), word);
  // Ensure Kashida NEVER immediately follows a non-left-joining letter or splits 'لا'
  const chars = Array.from(res.text);
  for (let i = 0; i < chars.length; i++) {
    if (chars[i] === '\u0640' && i > 0 && chars[i - 1] !== '\u0640') {
      assert.ok(!sb.ARABIC_NON_LEFT_JOINING.has(chars[i - 1]), `Illegal kashida after ${chars[i - 1]} in ${res.text}`);
    }
  }
}
// Specifically confirm 'لا' ligature in 'الاحتراف' is preserved intact
const ihtiraf = sb.applyArabicHeadGap('الاحتراف', headBox, layerBox);
assert.ok(ihtiraf.text.includes('لا'), `Lam-Alef ligature broken in ${ihtiraf.text}`);

// 2. Non-joining & Lam-Alef-only words MUST have ZERO Kashida insertions
for (const blocked of ['دور', 'أرض', 'لا', 'وراء', 'أولاد', 'زور']) {
  const res = sb.applyArabicHeadGap(blocked, headBox, layerBox);
  assert.strictEqual(res.applied, false, `Should NOT insert kashida into ${blocked}: got ${res.text}`);
  assert.strictEqual(res.kashidaCount, 0);
  assert.strictEqual(res.text, blocked);
  assert.ok(!res.text.includes('\u0640'));
}

// 3. Diacritics MUST stay bound to their base letter (never split by Kashida)
const vowelled = 'مُسْتَقْبَلُكَ';
const vRes = sb.applyArabicHeadGap(vowelled, headBox, layerBox);
assert.strictEqual(vRes.applied, true);
assert.strictEqual(vRes.mode, 'kashida');
assert.strictEqual(vRes.text.replace(/\u0640/g, ''), vowelled);
assert.ok(!/\u0640[\u064B-\u065F]/.test(vRes.text), `Kashida split a diacritic in ${vRes.text}`);

// 4. Multi-word Arabic title uses balanced word-gap spacing around speaker head
const multi = sb.applyArabicHeadGap('ليش إعلانك يوقف؟', headBox, layerBox);
assert.strictEqual(multi.applied, true);
assert.strictEqual(multi.mode, 'word_gap');
assert.ok(multi.wordGapPx > 80);
assert.ok(multi.html.includes('head-gap-spacer'));

// 5. Undetected head box leaves text untouched
const noHead = sb.applyArabicHeadGap('مستقبلك', { detected: false }, layerBox);
assert.strictEqual(noHead.applied, false);
assert.strictEqual(noHead.text, 'مستقبلك');

// 6. Verify hairlineFrame handles style_compiler object-shaped background cleanly (no [object Object])
const hlObj = sb.renderCardHtml({
  type: 'hairlineFrame',
  kicker: 'تحرير',
  headline: 'عنوان نظيف',
  lineWidth: 1.0,
  cornerTicks: true,
  background: { color: 'rgba(18,18,20,0.55)', borderRadius: 6, borderColor: 'rgba(255,255,255,0.22)', borderWidth: 1.0 },
}, 1, 1080, { white: '#F5F2EC', black: '#141312' });
assert.ok(!hlObj.html.includes('[object Object]'), 'hairlineFrame must never emit [object Object]');
assert.ok(hlObj.html.includes('rgba(18,18,20,0.55)'));

console.log('KASHIDA_TESTS_OK');
"""
        proc = subprocess.run(
            [hr._node_bin(), "-e", node_script],
            cwd=str(hr.ROOT),
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(proc.returncode, 0, f"Node Kashida test failed:\n{proc.stderr}\n{proc.stdout}")
        self.assertIn("KASHIDA_TESTS_OK", proc.stdout)

    def test_hairline_frame_device_mockup_and_depth_title_bake_in_chromium(self):
        with tempfile.TemporaryDirectory(prefix="sadeq-new-cards-") as td:
            root = Path(td)
            # Create a real screenshot PNG for deviceMockup
            screen_png = root / "app_screen.png"
            im = Image.new("RGB", (440, 860), (22, 34, 52))
            draw = ImageDraw.Draw(im)
            draw.rounded_rectangle((28, 80, 412, 340), radius=24, fill=(226, 168, 87))
            draw.rounded_rectangle((28, 380, 412, 740), radius=24, fill=(44, 68, 98))
            im.save(screen_png, format="PNG")

            head_box = {
                "detected": True,
                "cx": 0.50,
                "cy": 0.28,
                "width": 0.24,
                "height": 0.26,
                "left_x": 0.38,
                "right_x": 0.62,
                "top_y": 0.15,
                "bottom_y": 0.41,
            }
            cards = [
                {
                    "id": "card_hairline",
                    "type": "hairlineFrame",
                    "kicker": "تحليل الحملة",
                    "indexLabel": "01 / 03",
                    "headline": "إطار هندسي نظيف للتركيز",
                    "subtitle": "خط رفيع مع علامات زوايا دقيقة بدون ضوضاء بصرية",
                },
                {
                    "id": "card_phone_img",
                    "type": "deviceMockup",
                    "device": "phone",
                    "imagePath": str(screen_png),
                    "title": "واجهة حقيقية",
                    "label": "معاينة مباشرة",
                    "rotateY": -15,
                    "rotateX": 7,
                },
                {
                    "id": "card_phone_metric",
                    "type": "deviceMockup",
                    "device": "phone",
                    "kicker": "نمو المبيعات",
                    "value": "+64%",
                    "delta": "آخر 30 يوم",
                    "label": "تحسن معدل التحويل",
                    "metrics": [{"label": "الاحتفاظ", "value": "71%"}, {"label": "النقرات", "value": "3.8%"}],
                },
                {
                    "id": "card_laptop",
                    "type": "deviceMockup",
                    "device": "laptop",
                    "kicker": "لوحة التحكم",
                    "title": "تقرير الأداء الأسبوعي",
                    "value": "4.6x",
                    "delta": "ROAS",
                },
                {
                    "id": "depth_kashida",
                    "type": "depthTitle",
                    "zPlane": "behind_subject",
                    "x": 50,
                    "y": 24,
                    "headline": "الاحتراف",
                    "headBox": head_box,
                },
                {
                    "id": "depth_word_gap",
                    "type": "depthTitle",
                    "zPlane": "behind_subject",
                    "x": 50,
                    "y": 24,
                    "headline": "سر الانتشار",
                    "headBox": head_box,
                },
            ]
            baked = hr._bake_sprites(cards, 1080, 1920, "", None, root / "bake", dpr=1)
            self.assertEqual(len(baked), len(cards))
            for card in cards:
                info = baked[card["id"]]
                p = Path(info["path"])
                self.assertTrue(p.is_file(), f"Missing baked sprite for {card['id']}")
                rgba = Image.open(p).convert("RGBA")
                self.assertGreater(ImageStat.Stat(rgba.getchannel("A")).mean[0], 4.0)

            self.assertEqual(baked["depth_kashida"]["headGap"]["mode"], "kashida")
            self.assertGreaterEqual(baked["depth_kashida"]["headGap"]["kashidaCount"], 2)
            self.assertEqual(baked["depth_word_gap"]["headGap"]["mode"], "word_gap")
            self.assertGreater(baked["depth_word_gap"]["headGap"]["wordGapPx"], 80)


class TestHybridMotionDepthEndToEnd(unittest.TestCase):
    def test_hybrid_render_and_preflight_with_head_gap_new_cards_rack_focus_and_velocity_sfx(self):
        with tempfile.TemporaryDirectory(prefix="sadeq-motion-depth-e2e-") as td:
            root = Path(td)
            data_dir = root / "data"
            data_dir.mkdir()

            clip1 = _make_synthetic_clip(root / "c1.mp4", duration=2.0, width=720, height=1280, fps=30, color_hex="0x203144", tone_hz=280)
            clip2 = _make_synthetic_clip(root / "c2.mp4", duration=1.8, width=720, height=1280, fps=30, color_hex="0x3b2723", tone_hz=360)
            matte1 = _make_synthetic_matte(root / "matte1.mp4", duration=2.0, width=720, height=1280, fps=30)

            # Real screenshot image for deviceMockup
            shot_png = root / "device_shot.png"
            shot = Image.new("RGB", (360, 720), (18, 28, 42))
            sd = ImageDraw.Draw(shot)
            sd.rounded_rectangle((24, 60, 336, 260), radius=20, fill=(228, 172, 92))
            sd.rounded_rectangle((24, 300, 336, 620), radius=20, fill=(52, 86, 118))
            shot.save(shot_png, format="PNG")

            head_box = {
                "detected": True,
                "cx": 0.50,
                "cy": 0.27,
                "width": 0.24,
                "height": 0.26,
                "left_x": 0.38,
                "right_x": 0.62,
                "top_y": 0.14,
                "bottom_y": 0.40,
            }

            work_spec = {
                "assets": [
                    {"id": "a1", "path": str(clip1)},
                    {"id": "a2", "path": str(clip2)},
                ],
                "autoVelocitySfx": True,
                "rackFocus": [
                    {"start": 0.25, "end": 0.75, "fromPlane": "behind_subject", "toPlane": "subject", "maxSigma": 8.0},
                    {"start": 1.85, "end": 2.35, "fromPlane": "subject", "toPlane": "foreground", "maxSigma": 9.0},
                ],
                "timeline": [
                    {
                        "id": "clip_1",
                        "asset": "a1",
                        "start": 0.0,
                        "end": 1.8,
                        "transitionOut": {"preset": "rackFocus", "duration": 0.30},
                    },
                    {
                        "id": "clip_2",
                        "asset": "a2",
                        "start": 0.0,
                        "end": 1.6,
                    },
                ],
                "layers": [
                    {
                        "id": "depth_title_kashida",
                        "type": "depthTitle",
                        "zPlane": "behind_subject",
                        "start": 0.05,
                        "end": 1.35,
                        "x": 50,
                        "y": 24,
                        "headline": "مستقبلك",
                        "fontSize": 116,
                        "headBox": head_box,
                    },
                    {
                        "id": "hairline_card",
                        "type": "hairlineFrame",
                        "start": 0.65,
                        "end": 1.75,
                        "x": 50,
                        "y": 42,
                        "width": 76,
                        "kicker": "فكرة أساسية",
                        "indexLabel": "01",
                        "headline": "حركة متوازنة بدون مبالغة",
                        "subtitle": "توقيت سريع للدخول وخروج أنعم",
                        "anticipation": True,
                    },
                    {
                        "id": "device_card",
                        "type": "deviceMockup",
                        "device": "phone",
                        "imagePath": str(shot_png),
                        "start": 1.90,
                        "end": 3.00,
                        "x": 50,
                        "y": 44,
                        "width": 44,
                        "title": "نتائج الحملة",
                        "label": "واجهة حقيقية",
                        "squashStretch": True,
                    },
                ],
                "audio_tracks": {
                    "sfx": [
                        {"id": "explicit_open", "preset": "thump_soft", "at": 0.05, "volumeDb": -20.0},
                    ],
                },
                "film_finish": {
                    "matchWhiteBalance": True,
                    "grainOpacity": 0.12,
                },
            }

            # Also verify Style Pack audio_mix.velocity_sfx: true (both dict and built-in 'device-showcase' ID)
            sp_spec = dict(work_spec)
            sp_spec.pop("autoVelocitySfx")
            sp_spec["style_pack"] = {"id": "custom-motion", "audio_mix": {"velocity_sfx": True}}
            sp_plan = hr._normalize_work_spec(sp_spec, 720, 1280, 30)
            self.assertGreaterEqual(len(sp_plan["auto_velocity_sfx"]), 1)

            ds_spec = dict(work_spec)
            ds_spec.pop("autoVelocitySfx")
            ds_spec["style_pack"] = "device-showcase"
            ds_plan = hr._normalize_work_spec(ds_spec, 720, 1280, 30)
            self.assertGreaterEqual(len(ds_plan["auto_velocity_sfx"]), 1)

            # 1. Full hybrid render
            out_mp4 = root / "upgraded_reel.mp4"
            res = hr.render_work(
                work_spec,
                out_mp4,
                width=720,
                height=1280,
                fps=30,
                data_dir=data_dir,
                vision_matte_fn=lambda _info: {"matte_path": str(matte1), "head_box": head_box},
            )
            self.assertTrue(out_mp4.is_file())
            self.assertGreater(out_mp4.stat().st_size, 30_000)
            self.assertTrue(res["depth_enabled"])
            self.assertTrue(res["rack_focus_enabled"])
            self.assertTrue(res["audio_enabled"])
            self.assertGreaterEqual(res["auto_velocity_sfx_count"], 1)

            # Confirm every auto velocity SFX honors [-24, -17] dBFS and cooldown >= 0.65s
            auto_sfx = res["auto_velocity_sfx"]
            for s in auto_sfx:
                self.assertGreaterEqual(s["volumeDb"], -24.0)
                self.assertLessEqual(s["volumeDb"], -17.0)
                self.assertGreaterEqual(s["pitchRatio"], 0.96)
                self.assertLessEqual(s["pitchRatio"], 1.04)
                self.assertGreaterEqual(abs(s["at"] - 0.05), 0.65 - 1e-6)
            for a, b in zip(auto_sfx, auto_sfx[1:]):
                self.assertGreaterEqual(b["at"] - a["at"], 0.65 - 1e-6)

            probe = _ffprobe_json(out_mp4)
            v_stream = next(s for s in probe["streams"] if s["codec_type"] == "video")
            a_stream = next(s for s in probe["streams"] if s["codec_type"] == "audio")
            self.assertEqual((int(v_stream["width"]), int(v_stream["height"])), (720, 1280))
            self.assertEqual(int(a_stream["sample_rate"]), 48000)
            self.assertEqual(int(a_stream["channels"]), 2)

            f_early = _extract_frame(out_mp4, 1.05)
            f_late = _extract_frame(out_mp4, 2.45)
            diff = sum(ImageStat.Stat(ImageChops.difference(f_early, f_late)).mean) / 3.0
            self.assertGreater(diff, 8.0, "Early hairlineFrame and late deviceMockup scenes must differ visually")

            # 2. Visual preflight contact sheet featuring depthTitle, hairlineFrame, deviceMockup, & rackFocus
            out_sheet = root / "preflight_upgraded.png"
            pre = hr.render_preflight_sheet(
                work_spec,
                out_sheet,
                width=720,
                height=1280,
                data_dir=data_dir,
            )
            self.assertTrue(out_sheet.is_file())
            sheet_im = Image.open(out_sheet).convert("RGB")
            self.assertEqual(sheet_im.size, (pre["width"], pre["height"]))
            self.assertGreaterEqual(pre["tile_count"], 4)
            self.assertGreater(sum(ImageStat.Stat(sheet_im).mean), 30.0)


if __name__ == "__main__":
    unittest.main()
