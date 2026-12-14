"""End-to-end tests for native Apple Vision OCR (`vision_ocr`) and audio forensics (`audio_forensics`)."""

from __future__ import annotations

import array
import hashlib
import json
import math
import os
import random
import shutil
import subprocess
import tempfile
import time
import unittest
import wave
from pathlib import Path

try:
    from PIL import Image, ImageDraw, ImageFont  # type: ignore
except ImportError:
    Image = ImageDraw = ImageFont = None  # type: ignore

import audio_forensics as af
import vision_ocr as vo

try:
    import arabic_reshaper  # type: ignore
    from bidi.algorithm import get_display  # type: ignore
except ImportError:
    arabic_reshaper = None
    get_display = None


def _shape_arabic(text: str) -> str:
    if arabic_reshaper is not None and get_display is not None:
        return get_display(arabic_reshaper.reshape(text))
    return text


def _pick_arabic_font(size: int) -> ImageFont.FreeTypeFont:
    candidates = (
        Path('/System/Library/Fonts/GeezaPro.ttc'),
        Path.home() / 'Library/Fonts/Almarai-Bold.ttf',
        Path.home() / 'Library/Fonts/Alexandria-VariableFont_wght.ttf',
        Path('/System/Library/Fonts/Supplemental/Baghdad.ttc'),
    )
    for path in candidates:
        if path.is_file():
            return ImageFont.truetype(str(path), size)
    raise unittest.SkipTest('No local Arabic TrueType/TTC font available for rendering test PNG')


def _pick_latin_font(size: int) -> ImageFont.FreeTypeFont:
    candidates = (
        Path('/System/Library/Fonts/Helvetica.ttc'),
        Path('/System/Library/Fonts/SFNS.ttf'),
        Path('/System/Library/Fonts/Supplemental/Arial Bold.ttf'),
        Path('/System/Library/Fonts/Supplemental/Arial.ttf'),
    )
    for path in candidates:
        if path.is_file():
            return ImageFont.truetype(str(path), size)
    raise unittest.SkipTest('No local Latin TrueType/TTC font available for rendering test PNG')


def _render_bilingual_test_frame(
    out_path: Path,
    *,
    hero_ar: str = 'تصميم فاخر',
    chest_ar: str = 'شقة حديثة في بغداد',
    lower_en: str = 'LUXURY LIVING 2026',
) -> None:
    """Render a crisp 1080x1920 portrait frame with Arabic hero + Arabic chest + English lower-third."""
    img = Image.new('RGB', (1080, 1920), (16, 18, 24))
    draw = ImageDraw.Draw(img)

    hero_font = _pick_arabic_font(124)
    chest_font = _pick_arabic_font(46)
    latin_font = _pick_latin_font(44)

    # Upper depth zone (center_y ~ 0.18 -> upper_depth)
    draw.text((540, 340), _shape_arabic(hero_ar), font=hero_font, fill=(245, 230, 184), anchor='mm')
    # Chest caption safe zone (center_y ~ 0.63 -> chest_caption)
    draw.text((540, 1210), _shape_arabic(chest_ar), font=chest_font, fill=(255, 255, 255), anchor='mm')
    # Lower third zone (center_y ~ 0.83 -> lower_third)
    draw.text((540, 1600), lower_en, font=latin_font, fill=(235, 238, 244), anchor='mm')

    img.save(out_path, format='PNG')


def _write_mono_wav(path: Path, samples: list[float], sample_rate: int = 44100) -> None:
    pcm = array.array(
        'h',
        (max(-32767, min(32767, int(round(v * 32767.0)))) for v in samples),
    )
    with wave.open(str(path), 'wb') as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm.tobytes())


def _build_synthetic_120bpm_wav(path: Path, duration_sec: float = 8.0, sample_rate: int = 44100) -> None:
    """Synthesize a 120 BPM WAV with kicks every 0.50s, bass drop at 3.0s, pops, whoosh & riser."""
    n = int(round(duration_sec * sample_rate))
    buf = [0.0] * n

    # Gentle harmonic background bed.
    for i in range(n):
        t = i / sample_rate
        buf[i] += 0.03 * math.sin(2.0 * math.pi * 220.0 * t) + 0.02 * math.sin(2.0 * math.pi * 330.0 * t)

    # 120 BPM kick beats every 0.50s (0.0, 0.5, 1.0, ..., 7.5).
    beat_count = int(duration_sec / 0.50)
    for k in range(beat_count):
        t0 = k * 0.50
        s0 = int(round(t0 * sample_rate))
        dur_k = int(round(0.09 * sample_rate))
        amp = 0.25 if t0 < 3.0 else 0.32
        for j in range(min(dur_k, n - s0)):
            u = j / sample_rate
            freq = 125.0 * math.exp(-u * 14.0) + 48.0
            env = math.exp(-u * 26.0)
            buf[s0 + j] += amp * env * math.sin(2.0 * math.pi * freq * u)

    # Bass drop at t = 3.0s (sustained sub-bass <180 Hz jump > +10 dB).
    s_drop = int(round(3.0 * sample_rate))
    drop_len = int(round(0.90 * sample_rate))
    for j in range(min(drop_len, n - s_drop)):
        u = j / sample_rate
        fade_out = min(1.0, max(0.0, (0.90 - u) / 0.06))
        env = min(1.0, u / 0.015) * math.exp(-u * 1.4) * fade_out
        buf[s_drop + j] += (
            0.65 * env * math.sin(2.0 * math.pi * 58.0 * u)
            + 0.25 * env * math.sin(2.0 * math.pi * 116.0 * u)
        )

    # Sharp high-frequency pop transients (45 ms, 4400 Hz) at 1.25s, 2.25s, 5.25s.
    for t_pop in (1.25, 2.25, 5.25):
        sp = int(round(t_pop * sample_rate))
        pop_len = int(round(0.045 * sample_rate))
        for j in range(min(pop_len, n - sp)):
            u = j / sample_rate
            env = math.sin(math.pi * u / 0.045) ** 2
            buf[sp + j] += 0.35 * env * math.sin(2.0 * math.pi * 4400.0 * u)

    # Broadband mid-band whoosh at t = 4.20s (220 ms).
    rng = random.Random(2026)
    sw = int(round(4.20 * sample_rate))
    whoosh_len = int(round(0.22 * sample_rate))
    prev = 0.0
    for j in range(min(whoosh_len, n - sw)):
        u = j / sample_rate
        prev = 0.72 * prev + 0.28 * rng.uniform(-1.0, 1.0)
        buf[sw + j] += 0.45 * math.sin(math.pi * u / 0.22) * prev

    # Rising energy ramp riser (5.45s..5.98s) leading directly into a cut at 6.00s.
    s_ris = int(round(5.45 * sample_rate))
    ris_len = int(round(0.53 * sample_rate))
    for j in range(min(ris_len, n - s_ris)):
        u = j / sample_rate
        frac = j / max(1, ris_len)
        env = 0.03 + 0.55 * (frac ** 2.2)
        freq = 350.0 + 1800.0 * frac
        buf[s_ris + j] += env * math.sin(2.0 * math.pi * freq * u)

    _write_mono_wav(path, buf, sample_rate=sample_rate)


def _build_pure_tempo_wav(path: Path, target_bpm: float, duration_sec: float = 8.0, sample_rate: int = 44100) -> None:
    n = int(round(duration_sec * sample_rate))
    buf = [0.0] * n
    period = 60.0 / target_bpm
    t = 0.0
    while t < duration_sec - 0.1:
        s0 = int(round(t * sample_rate))
        for j in range(min(int(round(0.08 * sample_rate)), n - s0)):
            u = j / sample_rate
            buf[s0 + j] += 0.42 * math.exp(-u * 26.0) * math.sin(
                2.0 * math.pi * (120.0 * math.exp(-u * 14.0) + 50.0) * u
            )
        t += period
    _write_mono_wav(path, buf, sample_rate=sample_rate)


class VisionOCRAnalyticsUnitTests(unittest.TestCase):
    def test_aggregate_ocr_frames_empty_and_uniform_scale(self):
        empty = vo.aggregate_ocr_frames([])
        self.assertEqual(empty['primary_script'], 'none')
        self.assertEqual(empty['dominant_caption_zone'], 'none')
        self.assertFalse(empty['has_hero_scale_contrast'])
        self.assertEqual(empty['avg_words_per_caption'], 0.0)
        self.assertEqual(empty['text_density_ratio'], 0.0)

        uniform = vo.aggregate_ocr_frames([
            {
                'index': 0,
                'timestamp': 0.0,
                'boxes': [
                    {'text': 'كابشن أول', 'confidence': 0.95, 'x': 0.2, 'y': 0.60, 'w': 0.6, 'h': 0.035},
                ],
            },
            {
                'index': 1,
                'timestamp': 1.0,
                'boxes': [
                    {'text': 'كابشن ثاني هنا', 'confidence': 0.92, 'x': 0.2, 'y': 0.62, 'w': 0.6, 'h': 0.038},
                ],
            },
        ])
        self.assertEqual(uniform['primary_script'], 'arabic')
        self.assertEqual(uniform['dominant_caption_zone'], 'chest_caption')
        self.assertFalse(uniform['has_hero_scale_contrast'])
        self.assertAlmostEqual(uniform['text_density_ratio'], 1.0, places=4)
        self.assertAlmostEqual(uniform['avg_words_per_caption'], 2.5, places=2)

    def test_ocr_frames_validation_guards(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data_dir = root / 'data'
            empty_res = vo.ocr_frames([], data_dir=data_dir)
            self.assertEqual(empty_res['frame_count'], 0)
            self.assertEqual(empty_res['primary_script'], 'none')

            with self.assertRaises(FileNotFoundError):
                vo.ocr_frames([root / 'missing.png'], data_dir=data_dir)

            dummy = root / 'dummy.png'
            dummy.write_bytes(b'x')
            with self.assertRaises(ValueError):
                vo.ocr_frames([dummy], data_dir=data_dir, timestamps=[0.0, 1.0])
            with self.assertRaises(ValueError):
                vo.ocr_frames([dummy], data_dir=data_dir, recognition_level='ultra')


@unittest.skipUnless(vo.is_available(), 'macOS Apple Vision + swiftc required')
class VisionOCREndToEndTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.data_dir = self.root / 'data'
        self.src_dir = self.root / 'frames'
        self.src_dir.mkdir(parents=True, exist_ok=True)

    def tearDown(self):
        self.temp.cleanup()

    def test_swift_compiles_with_zero_warnings_and_caches_binary(self):
        # Strict 0-warning verification via -warnings-as-errors.
        strict_out = self.root / 'strict_check_bin'
        proc = subprocess.run(
            ['swiftc', '-O', '-warnings-as-errors', str(vo.swift_source_path()), '-o', str(strict_out)],
            capture_output=True,
            text=True,
            timeout=120,
        )
        self.assertEqual(proc.returncode, 0, f'swiftc failed: {proc.stderr}')
        self.assertEqual((proc.stderr or '').strip(), '', f'Unexpected swiftc warnings: {proc.stderr}')

        # Verify on-demand compilation caches strictly inside <data_dir>/.render-cache/bin/vision_ocr-<sha>.
        bin1 = vo.ensure_binary(self.data_dir)
        self.assertTrue(bin1.is_file())
        self.assertTrue(os.access(bin1, os.X_OK))
        self.assertGreater(bin1.stat().st_size, 10_000)
        self.assertEqual(bin1.parent, self.data_dir / '.render-cache' / 'bin')
        self.assertTrue(bin1.name.startswith('vision_ocr-'))
        # Repo root must stay clean of compiled binaries.
        self.assertFalse((vo.ROOT / 'vision_ocr').exists())

        # Second call must be a fast cache hit without recompiling.
        mtime1 = bin1.stat().st_mtime_ns
        t0 = time.monotonic()
        bin2 = vo.ensure_binary(self.data_dir)
        elapsed = time.monotonic() - t0
        self.assertEqual(bin1, bin2)
        self.assertEqual(bin2.stat().st_mtime_ns, mtime1)
        self.assertLess(elapsed, 0.25)

    def test_real_bilingual_arabic_english_ocr_hero_contrast_and_coords(self):
        if Image is None:
            self.skipTest('Pillow required to render synthetic bilingual PNG')
        frame1 = self.src_dir / 'frame_01.png'
        frame2 = self.src_dir / 'frame_02.png'
        frame3_blank = self.src_dir / 'frame_03_blank.png'

        _render_bilingual_test_frame(
            frame1,
            hero_ar='تصميم فاخر',
            chest_ar='شقة حديثة في بغداد',
            lower_en='LUXURY LIVING 2026',
        )
        # Repeat same hero + English lower-third on frame 2 with a new chest caption to verify deduplication.
        _render_bilingual_test_frame(
            frame2,
            hero_ar='تصميم فاخر',
            chest_ar='مساحات واسعة وإطلالة',
            lower_en='LUXURY LIVING 2026',
        )
        Image.new('RGB', (1080, 1920), (14, 16, 20)).save(frame3_blank, format='PNG')

        sha_before = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in (frame1, frame2, frame3_blank)}
        entries_before = sorted(p.name for p in self.src_dir.iterdir())

        res = vo.ocr_frames(
            [frame1, frame2, frame3_blank],
            data_dir=self.data_dir,
            timestamps=[0.5, 2.0, 4.0],
        )

        self.assertTrue(res['available'])
        self.assertEqual(res['engine'], 'apple_vision')
        self.assertEqual(res['frame_count'], 3)
        self.assertEqual(res['frames_with_text'], 2)
        self.assertAlmostEqual(res['text_density_ratio'], round(2.0 / 3.0, 4), places=3)
        self.assertEqual(res['primary_script'], 'mixed_bidi')
        self.assertTrue(res['has_hero_scale_contrast'])
        self.assertGreaterEqual(res['scale_contrast_ratio'], 1.7)
        self.assertIn(res['dominant_caption_zone'], ('upper_depth', 'chest_caption', 'lower_third'))
        self.assertGreaterEqual(res['avg_words_per_caption'], 2.0)

        # Inspect Frame 1 boxes: verify top-left coordinate ordering, zones, scripts, and hero > chest/lower scale.
        f1_boxes = res['frames'][0]['boxes']
        self.assertGreaterEqual(len(f1_boxes), 3)
        zones_found = {b['zone']: b for b in f1_boxes}
        self.assertIn('upper_depth', zones_found)
        self.assertIn('chest_caption', zones_found)
        self.assertIn('lower_third', zones_found)

        hero_box = zones_found['upper_depth']
        chest_box = zones_found['chest_caption']
        lower_box = zones_found['lower_third']

        # Top-left normalized coordinates: y increases downward!
        for b in (hero_box, chest_box, lower_box):
            self.assertGreaterEqual(b['x'], 0.0)
            self.assertLessEqual(b['x'] + b['w'], 1.0001)
            self.assertGreaterEqual(b['y'], 0.0)
            self.assertLessEqual(b['y'] + b['h'], 1.0001)
            self.assertGreater(b['height_pct'], 0.0)
        self.assertLess(hero_box['center_y'], chest_box['center_y'])
        self.assertLess(chest_box['center_y'], lower_box['center_y'])
        self.assertGreater(hero_box['height_pct'], chest_box['height_pct'] * 1.5)
        self.assertEqual(hero_box['script'], 'arabic')
        self.assertEqual(chest_box['script'], 'arabic')
        self.assertEqual(lower_box['script'], 'latin')
        self.assertIn('LUXURY', lower_box['text'].upper())

        # Verify deduplication across frame 1 & frame 2 merged repeated texts with both timestamps.
        dedup = res['detected_texts']
        self.assertGreaterEqual(len(dedup), 3)
        english_entries = [d for d in dedup if 'LUXURY' in d['text'].upper()]
        self.assertEqual(len(english_entries), 1)
        self.assertEqual(english_entries[0]['timestamps'], [0.5, 2.0])
        self.assertEqual(english_entries[0]['zone'], 'lower_third')

        # Also test CLI --frames flag directly on frame1.
        binary = vo.ensure_binary(self.data_dir)
        cli_proc = subprocess.run(
            [str(binary), '--frames', str(frame1)],
            capture_output=True,
            text=True,
            timeout=30,
            check=True,
        )
        cli_json = json.loads(cli_proc.stdout)
        self.assertTrue(cli_json['ok'])
        self.assertEqual(cli_json['frame_count'], 1)
        self.assertGreaterEqual(cli_json['total_boxes'], 3)

        # Verify source frame files remained strictly read-only and source dir untouched.
        sha_after = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in (frame1, frame2, frame3_blank)}
        self.assertEqual(sha_after, sha_before)
        self.assertEqual(sorted(p.name for p in self.src_dir.iterdir()), entries_before)


@unittest.skipUnless(af.is_available(), 'Local FFmpeg required for audio forensics')
class AudioForensicsEndToEndTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.src_dir = self.root / 'audio'
        self.src_dir.mkdir(parents=True, exist_ok=True)

    def tearDown(self):
        self.temp.cleanup()

    def test_missing_file_raises(self):
        with self.assertRaises(FileNotFoundError):
            af.analyze_audio(self.src_dir / 'does_not_exist.wav')

    def test_synthetic_120bpm_wav_bpm_beatsync_lufs_bassdrop_and_sfx(self):
        wav_path = self.src_dir / 'beat_120bpm_forensics.wav'
        _build_synthetic_120bpm_wav(wav_path, duration_sec=8.0)

        sha_before = hashlib.sha256(wav_path.read_bytes()).hexdigest()
        entries_before = sorted(p.name for p in self.src_dir.iterdir())

        # Cuts aligned precisely on 0.50s beats (1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0).
        synced_cuts = [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0]
        res = af.analyze_audio(wav_path, cut_timestamps=synced_cuts)

        self.assertTrue(res['available'])
        self.assertTrue(res['has_audio'])
        self.assertAlmostEqual(res['duration_sec'], 8.0, delta=0.05)

        # Real EBU R128 loudness metrics.
        self.assertIsNotNone(res['integrated_lufs'])
        self.assertGreater(res['integrated_lufs'], -35.0)
        self.assertLess(res['integrated_lufs'], -3.0)
        self.assertIsNotNone(res['loudness_range_lu'])
        self.assertGreaterEqual(res['loudness_range_lu'], 0.0)
        self.assertIsNotNone(res['true_peak_dbtp'])
        self.assertLessEqual(res['true_peak_dbtp'], 0.5)
        self.assertIsNotNone(res['mean_volume_db'])

        # Music & energy profile.
        self.assertTrue(res['has_music_bed'])
        self.assertEqual(res['music_energy_profile'], 'music_driven_montage')

        # BPM in [115..125] + reliable beat grid.
        self.assertIsNotNone(res['bpm'])
        self.assertGreaterEqual(res['bpm'], 115.0)
        self.assertLessEqual(res['bpm'], 125.0)
        self.assertGreaterEqual(res['bpm_confidence'], 0.45)
        self.assertGreaterEqual(len(res['beat_times']), 12)

        # Beat-sync ratio >= 0.70 when cuts match 0.50s beats.
        self.assertGreaterEqual(res['beat_sync_ratio'], 0.70)
        self.assertEqual(res['cut_sync_mode'], 'beat_synced')
        self.assertEqual(res['cuts_analyzed'], len(synced_cuts))

        # Bass drop near 3.0s (> +6 dB low-band jump).
        self.assertGreaterEqual(len(res['bass_drops']), 1)
        near_3s = [d for d in res['bass_drops'] if abs(d['time'] - 3.0) <= 0.15]
        self.assertGreaterEqual(len(near_3s), 1, f'Expected bass drop near 3.0s, got {res["bass_drops"]}')
        self.assertGreater(near_3s[0]['jump_db'], 6.0)

        # SFX transient spotting across Sadeq Studio cues.
        sfx_events = res['sfx_events']
        self.assertGreaterEqual(len(sfx_events), 4)
        detected_cues = {ev['cue'] for ev in sfx_events}
        for cue in detected_cues:
            self.assertIn(cue, af.VALID_SFX_CUES)
        self.assertTrue(
            bool(detected_cues & {'pop_subtle', 'tick_muted'}),
            f'Expected high-freq pop/tick SFX in {sfx_events}',
        )
        self.assertIn('thump_soft', detected_cues)
        self.assertIn('whoosh_soft', detected_cues)
        self.assertIn('riser_soft', detected_cues)

        # Verify crisp pop timestamps landed near 1.25s, 2.25s, 5.25s.
        pop_times = [ev['time'] for ev in sfx_events if ev['cue'] in ('pop_subtle', 'tick_muted')]
        for expected_t in (1.25, 2.25, 5.25):
            self.assertTrue(
                any(abs(pt - expected_t) <= 0.10 for pt in pop_times),
                f'Missing pop transient near {expected_t}s; detected pops={pop_times}',
            )

        # Concise Arabic summary populated.
        self.assertTrue(isinstance(res['audio_summary_ar'], str) and len(res['audio_summary_ar']) > 15)
        self.assertIn('LUFS', res['audio_summary_ar'])
        self.assertIn('BPM', res['audio_summary_ar'])

        # Off-beat cuts must yield speech_clause_synced (< 0.30).
        offbeat_cuts = [0.25, 0.75, 1.75, 2.75, 3.75]
        res_off = af.analyze_audio(wav_path, cut_timestamps=offbeat_cuts)
        self.assertLess(res_off['beat_sync_ratio'], 0.30)
        self.assertEqual(res_off['cut_sync_mode'], 'speech_clause_synced')

        # Strictly read-only: source WAV untouched and zero temp files written next to it.
        self.assertEqual(hashlib.sha256(wav_path.read_bytes()).hexdigest(), sha_before)
        self.assertEqual(sorted(p.name for p in self.src_dir.iterdir()), entries_before)

    def test_octave_error_resistance_at_70bpm_and_140bpm(self):
        wav70 = self.src_dir / 'k70.wav'
        wav140 = self.src_dir / 'k140.wav'
        _build_pure_tempo_wav(wav70, 70.0)
        _build_pure_tempo_wav(wav140, 140.0)

        r70 = af.analyze_audio(wav70)
        r140 = af.analyze_audio(wav140)
        self.assertIsNotNone(r70['bpm'])
        self.assertIsNotNone(r140['bpm'])
        self.assertAlmostEqual(r70['bpm'], 70.0, delta=3.0)
        self.assertAlmostEqual(r140['bpm'], 140.0, delta=3.0)

    def test_video_without_audio_stream_and_60s_speed_budget(self):
        silent_mp4 = self.src_dir / 'video_only.mp4'
        subprocess.run(
            [
                'ffmpeg', '-v', 'error',
                '-f', 'lavfi', '-i', 'color=c=black:s=160x160:r=10:d=1',
                '-an', '-c:v', 'libx264', '-preset', 'ultrafast', '-y', str(silent_mp4),
            ],
            check=True,
        )
        r_silent = af.analyze_audio(silent_mp4, cut_timestamps=[0.5])
        self.assertFalse(r_silent['has_audio'])
        self.assertIsNone(r_silent['bpm'])
        self.assertIsNone(r_silent['integrated_lufs'])
        self.assertIn('لا يوجد', r_silent['audio_summary_ar'])

        # 60-second audio track performance check: must complete in < 1.5s!
        long_mp4 = self.src_dir / 'perf_60s.mp4'
        subprocess.run(
            [
                'ffmpeg', '-v', 'error',
                '-f', 'lavfi', '-i', 'color=c=black:s=160x120:r=10:d=60',
                '-f', 'lavfi', '-i', 'sine=frequency=110:sample_rate=44100:duration=60',
                '-c:v', 'libx264', '-preset', 'ultrafast', '-c:a', 'aac', '-y', str(long_mp4),
            ],
            check=True,
        )
        t0 = time.monotonic()
        r_long = af.analyze_audio(long_mp4, cut_timestamps=[5.0, 15.0, 30.0, 45.0])
        wall = time.monotonic() - t0
        self.assertTrue(r_long['has_audio'])
        self.assertAlmostEqual(r_long['duration_sec'], 60.0, delta=0.5)
        self.assertLess(wall, 1.5, f'60s audio forensics took {wall:.3f}s (budget < 1.5s)')


if __name__ == '__main__':
    unittest.main()
