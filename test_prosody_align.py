"""Unit & synthetic-audio/video boundary tests for prosody_align.py and speech_worker.py upgrades."""

from __future__ import annotations

import array
import copy
import math
import shutil
import struct
import subprocess
import tempfile
import time
import unittest
import wave
from pathlib import Path

import prosody_align as pa
import speech_edit as se
import speech_worker as sw


def _synth_tone_f32(
    duration_sec: float,
    sr: int,
    segments: list[tuple[float, float, float, float, float]],
) -> array.array:
    """Synthesize mono float32 audio with (start, end, amp, f0_start_hz, f0_end_hz) tones."""
    n = int(round(duration_sec * sr))
    buf = [0.0] * n
    for start, end, amp, f0_a, f0_b in segments:
        s0 = max(0, min(n, int(round(start * sr))))
        s1 = max(s0, min(n, int(round(end * sr))))
        length = max(1, s1 - s0)
        phase = 0.0
        for idx in range(s0, s1):
            frac = (idx - s0) / float(length)
            freq = f0_a + (f0_b - f0_a) * frac
            phase += 2.0 * math.pi * freq / float(sr)
            # Mild 10ms fade-in/out to prevent clicks
            env = 1.0
            fade = min(length // 4, int(sr * 0.01))
            if fade > 0:
                if idx - s0 < fade:
                    env = (idx - s0) / float(fade)
                elif s1 - 1 - idx < fade:
                    env = (s1 - 1 - idx) / float(fade)
            buf[idx] += amp * env * math.sin(phase)
    return array.array('f', (max(-1.0, min(1.0, v)) for v in buf))


def _write_wav_16bit(path: Path, samples: array.array, sr: int) -> None:
    with wave.open(str(path), 'wb') as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        pcm = array.array('h', (max(-32767, min(32767, int(round(v * 32767.0)))) for v in samples))
        wf.writeframes(pcm.tobytes())


class CommercialLicenseGuardTests(unittest.TestCase):
    def test_approved_apache_models_and_notices(self):
        ar = pa.validate_commercial_model(pa.ARABIC_CTC_MODEL)
        en = pa.validate_commercial_model(pa.ENGLISH_CTC_MODEL)
        self.assertEqual(ar['model_id'], 'jonatasgrosman/wav2vec2-large-xlsr-53-arabic')
        self.assertEqual(ar['license'], 'Apache-2.0')
        self.assertTrue(ar['commercial_safe'])
        self.assertEqual(en['model_id'], 'facebook/wav2vec2-base-960h')
        self.assertEqual(en['license'], 'Apache-2.0')
        self.assertTrue(any('BSD-2-Clause' in n for n in pa.ALIGNER_DEPENDENCY_NOTICES))
        self.assertEqual(pa.get_model_spec('ar')['model_id'], pa.ARABIC_CTC_MODEL)
        self.assertEqual(pa.get_model_spec('en')['model_id'], pa.ENGLISH_CTC_MODEL)

    def test_mms_and_cc_by_nc_models_are_explicitly_rejected(self):
        forbidden = [
            'facebook/mms-300m-1130-forced-aligner',
            'MahmoudAshraf/mms-300m-1130-forced-aligner',
            'MMS-300M-1130',
            'MMS_FA',
            'torchaudio.pipelines.MMS_FA',
            'facebook/mms-1b-all',
            'some-org/model-cc-by-nc-4.0',
            'unapproved/random-ctc-model',
            '',
        ]
        for bad_id in forbidden:
            with self.subTest(model_id=bad_id):
                with self.assertRaises(pa.CommercialLicenseError):
                    pa.validate_commercial_model(bad_id)

        with self.assertRaises(pa.CommercialLicenseError):
            pa.validate_commercial_model(pa.ARABIC_CTC_MODEL, license_hint='CC-BY-NC-4.0')

        # Must also reject immediately inside align_words_ctc even before checking local weights
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(pa.CommercialLicenseError):
                pa.align_words_ctc(
                    Path(tmp) / 'audio.f32',
                    [{'text': 'گال', 'start': 0.0, 'end': 0.4}],
                    data_dir=tmp,
                    model_id='facebook/mms-300m-1130-forced-aligner',
                )


class IraqiNormalizationAndAlignmentTests(unittest.TestCase):
    def test_iraqi_orthography_normalization_preserves_display_text(self):
        self.assertEqual(pa.normalize_for_ctc_arabic('گال'), 'قال')
        self.assertEqual(pa.normalize_for_ctc_arabic('چان'), 'جان')
        self.assertEqual(pa.normalize_for_ctc_arabic('پروفايل'), 'بروفايل')
        self.assertEqual(pa.normalize_for_ctc_arabic('ڤيديو'), 'فيديو')
        self.assertEqual(pa.normalize_for_ctc_arabic('أكبر إعلان آلة'), 'اكبر اعلان الة')
        self.assertEqual(pa.normalize_for_ctc_arabic('جـــميلٌ'), 'جميل')
        # Clitics و/ب/ل/ال remain intact
        self.assertEqual(pa.normalize_for_ctc_arabic('وبالكتاب'), 'وبالكتاب')
        self.assertEqual(pa.normalize_for_ctc_arabic('للحجز'), 'للحجز')
        self.assertTrue(pa.has_arabic_clitic('وبالكتاب'))
        self.assertTrue(pa.has_arabic_clitic('المزرعة'))

        orig_words = [
            {'text': 'گال', 'start': 0.2, 'end': 0.5, 'confidence': 0.9},
            {'text': 'چان', 'start': 0.6, 'end': 0.9, 'confidence': 0.85},
            {'text': 'پروفايل', 'start': 1.0, 'end': 1.4, 'confidence': 0.8},
            {'text': 'وبالكتاب', 'start': 1.5, 'end': 2.0, 'confidence': 0.88},
        ]
        snapshot = copy.deepcopy(orig_words)
        prepared = pa.prepare_alignment_words(orig_words, language='ar')
        self.assertEqual([p['display'] for p in prepared], ['گال', 'چان', 'پروفايل', 'وبالكتاب'])
        self.assertEqual([p['align_text'] for p in prepared], ['قال', 'جان', 'بروفايل', 'وبالكتاب'])
        self.assertEqual(orig_words, snapshot)

    def test_onset_compensation_micro_gap_merging_and_needs_review(self):
        words = [
            {'text': 'گال', 'start': 0.500, 'end': 1.000, 'confidence': 0.91},
            # 15ms gap before onset comp -> -25ms onset must clamp strictly to prev_end=1.000
            {'text': 'چان', 'start': 1.015, 'end': 1.400, 'confidence': 0.82},
            # 70ms raw gap -> after -25ms onset comp becomes 45ms (<60ms) -> merged by extending prev end
            {'text': 'وبالكتاب', 'start': 1.470, 'end': 1.900, 'confidence': 0.42},
            # 200ms raw gap -> after -25ms onset comp becomes 175ms (>=60ms) -> micro-breath preserved!
            {'text': 'پروفايل', 'start': 2.100, 'end': 2.500},
        ]
        out = pa.postprocess_aligned_words(words, onset_comp_ms=25.0, micro_gap_ms=60.0, review_conf_threshold=0.55)

        # Display text & clitics strictly preserved
        self.assertEqual([w['text'] for w in out], ['گال', 'چان', 'وبالكتاب', 'پروفايل'])
        self.assertTrue(out[2]['clitic_preserved'])

        # -25ms onset compensation + clamping
        self.assertAlmostEqual(out[0]['start'], 0.475, places=3)
        self.assertAlmostEqual(out[1]['start'], 1.000, places=3)

        # <60ms micro-gap between word 1 (1.400) and word 2 (1.445) merged cleanly
        self.assertAlmostEqual(out[2]['start'], 1.445, places=3)
        self.assertAlmostEqual(out[1]['end'], 1.445, places=3)

        # >=60ms gap between word 2 (1.900) and word 3 (2.075) preserved
        self.assertAlmostEqual(out[3]['start'], 2.075, places=3)
        self.assertAlmostEqual(out[2]['end'], 1.900, places=3)

        # Confidence & needs_review threshold behavior
        self.assertFalse(out[0]['needs_review'])
        self.assertFalse(out[1]['needs_review'])
        self.assertTrue(out[2]['needs_review'])  # 0.42 < 0.55
        self.assertTrue(out[3]['needs_review'])  # missing confidence

    def test_ctc_viterbi_align_synthetic_trellis(self):
        # 10 frames, vocab size 4 (0=blank, 1='ق', 2='ا', 3='ل')
        low = -6.0
        hi = -0.05
        frames = [[low] * 4 for _ in range(10)]
        # Target sequence: [1, 2, 3] peaking at frames [1-2], [4-5], [7-8]
        for f, tok in [(0, 0), (1, 1), (2, 1), (3, 0), (4, 2), (5, 2), (6, 0), (7, 3), (8, 3), (9, 0)]:
            frames[f][tok] = hi
        spans = pa.ctc_viterbi_align(frames, [1, 2, 3], blank_id=0)
        self.assertEqual(len(spans), 3)
        self.assertEqual((spans[0]['start_frame'], spans[0]['end_frame']), (1, 3))
        self.assertEqual((spans[1]['start_frame'], spans[1]['end_frame']), (4, 6))
        self.assertEqual((spans[2]['start_frame'], spans[2]['end_frame']), (7, 9))
        self.assertTrue(all(s['confidence'] > 0.9 for s in spans))

    def test_align_words_ctc_degrades_cleanly_without_cached_weights(self):
        with tempfile.TemporaryDirectory() as tmp:
            pcm = Path(tmp) / 'audio.f32'
            pcm.write_bytes(_synth_tone_f32(1.0, 16000, [(0.1, 0.5, 0.2, 180, 180)]).tobytes())
            words = [{'text': 'گال', 'start': 0.1, 'end': 0.5}]
            res = pa.align_words_ctc(pcm, words, data_dir=tmp, language='ar')
            self.assertFalse(res['aligned'])
            self.assertEqual(res['model_id'], pa.ARABIC_CTC_MODEL)
            self.assertEqual(res['license'], 'Apache-2.0')
            self.assertIn('cached_model_weights_not_found', res['reason'])
            self.assertEqual(res['words'][0]['text'], 'گال')
            self.assertTrue(res['needs_review'])

    def test_align_words_ctc_happy_path_with_mocked_local_wav2vec2(self):
        if pa.np is None:
            self.skipTest('Runs full torch + Numba CTC happy path under .venv-asr')
        import sys
        import types
        import torch
        from unittest.mock import patch

        vocab = {'<pad>': 0, '|': 1, 'ق': 2, 'ا': 3, 'ل': 4, 'ج': 5, 'ن': 6}
        # Normalized sequence for ['گال', 'چان'] -> ['قال', '|', 'جان'] -> [2,3,4,1,5,3,6]
        frame_targets = [0, 2, 2, 3, 3, 4, 4, 1, 0, 5, 5, 3, 3, 6, 6, 0]
        logits_np = pa.np.full((1, len(frame_targets), len(vocab)), -8.0, dtype=pa.np.float32)
        for fi, tid in enumerate(frame_targets):
            logits_np[0, fi, tid] = 6.0

        class FakeTokenizer:
            pad_token_id = 0
            def get_vocab(self):
                return vocab

        class FakeProcessor:
            tokenizer = FakeTokenizer()
            @classmethod
            def from_pretrained(cls, path, local_files_only=False):
                assert local_files_only is True
                return cls()
            def __call__(self, audio, sampling_rate=16000, return_tensors='pt'):
                return {'input_values': torch.zeros((1, len(audio)))}

        class FakeModel:
            @classmethod
            def from_pretrained(cls, path, local_files_only=False):
                assert local_files_only is True
                return cls()
            def eval(self):
                return self
            def __call__(self, **kwargs):
                return types.SimpleNamespace(logits=torch.from_numpy(logits_np))

        fake_transformers = types.ModuleType('transformers')
        fake_transformers.AutoProcessor = FakeProcessor
        fake_transformers.Wav2Vec2ForCTC = FakeModel

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            model_dir = root / 'models' / 'jonatasgrosman--wav2vec2-large-xlsr-53-arabic'
            model_dir.mkdir(parents=True)
            (model_dir / 'config.json').write_text('{}')
            (model_dir / 'model.safetensors').write_bytes(b'stub')

            pcm = root / 'audio.f32'
            pcm.write_bytes(_synth_tone_f32(1.6, 16000, [(0.1, 1.5, 0.25, 160, 160)]).tobytes())
            words = [
                {'text': 'گال', 'start': 0.1, 'end': 0.7},
                {'text': 'چان', 'start': 0.9, 'end': 1.5},
            ]
            with patch.dict(sys.modules, {'transformers': fake_transformers}):
                res = pa.align_words_ctc(pcm, words, data_dir=root, language='ar')

        self.assertTrue(res['aligned'])
        self.assertEqual(res['model_id'], pa.ARABIC_CTC_MODEL)
        self.assertEqual(res['license'], 'Apache-2.0')
        # Iraqi display orthography strictly preserved after CTC alignment via قال/جان
        self.assertEqual([w['text'] for w in res['words']], ['گال', 'چان'])
        # Word 0 spans frames 1..7 (0.10..0.70s) -> -25ms onset comp gives 0.075s
        self.assertAlmostEqual(res['words'][0]['start'], 0.075, places=3)
        self.assertAlmostEqual(res['words'][0]['end'], 0.700, places=3)
        # Word 1 spans frames 9..15 (0.90..1.50s) -> -25ms onset comp gives 0.875s
        self.assertAlmostEqual(res['words'][1]['start'], 0.875, places=3)
        self.assertAlmostEqual(res['words'][1]['end'], 1.500, places=3)
        self.assertTrue(all(w['confidence'] > 0.95 for w in res['words']))
        self.assertTrue(all(w['needs_review'] is False for w in res['words']))


class LocalProsodyTests(unittest.TestCase):
    def test_prosody_extraction_on_synthetic_wav_and_f32(self):
        sr = 16000
        # Word 0: quiet steady 150Hz -> 150ms pause (micro_breath)
        # Word 1: LOUD emphasized rising chirp 160->260Hz + stretched -> 320ms pause (clause_boundary)
        # Word 2: quiet steady 145Hz -> 700ms pause (dead_air, clamp target 180..240ms, NEVER 0ms)
        # Word 3: quiet steady 150Hz
        audio = _synth_tone_f32(
            3.30,
            sr,
            [
                (0.10, 0.50, 0.08, 150.0, 150.0),
                (0.65, 1.35, 0.78, 160.0, 260.0),
                (1.67, 2.07, 0.08, 145.0, 145.0),
                (2.77, 3.17, 0.08, 150.0, 150.0),
            ],
        )
        words = [
            {'text': 'گال', 'start': 0.10, 'end': 0.50},
            {'text': 'أكبر', 'start': 0.65, 'end': 1.35},
            {'text': 'غلطة', 'start': 1.67, 'end': 2.07},
            {'text': 'چان', 'start': 2.77, 'end': 3.17},
        ]

        with tempfile.TemporaryDirectory() as tmp:
            f32_path = Path(tmp) / 'audio.f32'
            wav_path = Path(tmp) / 'audio.wav'
            f32_path.write_bytes(audio.tobytes())
            _write_wav_16bit(wav_path, audio, sr)

            for src in (f32_path, wav_path, audio):
                with self.subTest(source_type=type(src).__name__):
                    pros = pa.extract_prosody(src, words, sr=sr)
                    ws = pros['words']
                    self.assertEqual(len(ws), 4)

                    # Loud emphasized tone scores clearly highest and is flagged as emphasis candidate
                    self.assertGreater(ws[1]['delta_rms_db'], 5.0)
                    self.assertGreater(ws[1]['delta_f0_hz'], 30.0)
                    self.assertGreater(ws[1]['emphasis'], ws[0]['emphasis'] + 0.30)
                    self.assertGreater(ws[1]['emphasis'], ws[2]['emphasis'] + 0.30)
                    self.assertTrue(0.0 <= ws[1]['emphasis'] <= 1.0)
                    self.assertTrue(ws[1]['is_emphasis'])
                    self.assertIn('أكبر', pros['emphasis_words'])

                    # Pause classification exact checks (150ms, 320ms, 700ms)
                    self.assertEqual(ws[0]['gap_type'], 'micro_breath')
                    self.assertAlmostEqual(ws[0]['pause_after'], 0.150, places=2)
                    self.assertEqual(ws[1]['gap_type'], 'clause_boundary')
                    self.assertAlmostEqual(ws[1]['pause_after'], 0.320, places=2)
                    self.assertEqual(ws[2]['gap_type'], 'dead_air')
                    self.assertAlmostEqual(ws[2]['pause_after'], 0.700, places=2)
                    self.assertIsNotNone(ws[2]['clamp_target_ms'])
                    self.assertGreaterEqual(ws[2]['clamp_target_ms'], 180)
                    self.assertLessEqual(ws[2]['clamp_target_ms'], 240)
                    self.assertNotEqual(ws[2]['clamp_target_ms'], 0)

                    # Compact annotated transcript formatting
                    segs = [
                        {'start': 0.10, 'end': 1.35, 'text': 'گال أكبر', 'words': ws[:2]},
                        {'start': 1.67, 'end': 3.17, 'text': 'غلطة چان', 'words': ws[2:]},
                    ]
                    formatted = pa.format_prosody_transcript(segs)
                    lines = formatted.splitlines()
                    self.assertEqual(len(lines), 2)
                    self.assertRegex(lines[0], r'^\[0\.10-1\.35 \| E=\d\.\d{2} \| pause=0\.32s\] "گال أكبر"$')
                    self.assertIn('غلطة چان', lines[1])

    def test_numpy_prosody_speed_under_300ms_per_minute(self):
        if pa.np is None:
            self.skipTest('NumPy benchmark runs under .venv-asr')
        sr = 16000
        # 60 seconds of synthetic speech-like signal (150 words)
        t = pa.np.arange(sr * 60, dtype=pa.np.float32) / float(sr)
        sig = (0.15 * pa.np.sin(2.0 * math.pi * 165.0 * t)).astype(pa.np.float32)
        words = [
            {'text': 'كلمة', 'start': round(i * 0.40, 3), 'end': round(i * 0.40 + 0.28, 3)}
            for i in range(145)
        ]
        t0 = time.perf_counter()
        pros = pa.extract_prosody(sig, words, sr=sr)
        elapsed = time.perf_counter() - t0
        self.assertEqual(pros['summary']['word_count'], 145)
        self.assertEqual(pros['summary']['engine'], 'numpy')
        self.assertLess(elapsed, 0.30, f'Expected <0.30s/min in pure NumPy, got {elapsed:.3f}s')


class VisualAnchorSamplerTests(unittest.TestCase):
    def test_visual_light_points_and_safe_zones_on_synthetic_ffmpeg_clips(self):
        ffmpeg = shutil.which('ffmpeg') or '/opt/homebrew/bin/ffmpeg'
        if not Path(ffmpeg).exists():
            self.skipTest('ffmpeg not installed')

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            warm_clip = root / 'warm_portrait.mp4'
            cool_clip = root / 'cool_landscape.mp4'

            # Warm portrait clip (360x640) with dark shadow box at bottom & warm amber upper region
            subprocess.run(
                [
                    ffmpeg, '-v', 'error',
                    '-f', 'lavfi', '-i', 'color=c=#e6aa5f:s=360x640:d=1.0:r=15',
                    '-vf', 'drawbox=x=0:y=480:w=360:h=160:color=#141210:t=fill',
                    '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-y', str(warm_clip),
                ],
                check=True,
                capture_output=True,
            )
            # Cool landscape clip (640x360)
            subprocess.run(
                [
                    ffmpeg, '-v', 'error',
                    '-f', 'lavfi', '-i', 'color=c=#3c82e6:s=640x360:d=0.8:r=15',
                    '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-y', str(cool_clip),
                ],
                check=True,
                capture_output=True,
            )

            before_stat = warm_clip.stat()
            warm = pa.analyze_visual_anchors(warm_clip, sample_times=[0.2, 0.5, 0.8], use_mediapipe=False)
            cool = pa.analyze_visual_anchors(cool_clip, sample_times=[0.2, 0.6], use_mediapipe=False)
            after_stat = warm_clip.stat()

            # Source video remains strictly read-only with no files created beside it
            self.assertEqual(before_stat.st_mtime_ns, after_stat.st_mtime_ns)
            self.assertEqual(sorted(p.name for p in root.iterdir()), ['cool_landscape.mp4', 'warm_portrait.mp4'])

            # Light-point accuracy
            self.assertEqual(warm['width'], 360)
            self.assertEqual(warm['height'], 640)
            self.assertEqual(warm['aspect'], '9:16')
            self.assertLess(warm['p5_black_rgb'][0], 45)
            self.assertGreater(warm['p95_white_rgb'][0], 190)
            self.assertGreater(warm['warmth_shift'], 0.15)
            self.assertLess(cool['warmth_shift'], -0.15)

            # Safe zones obey chest y=56..70%, right-UI x<85%, and card zones are strictly clear of face_box
            chest = warm['safe_zones']['caption_chest']
            self.assertGreaterEqual(chest['y_min_pct'], 56.0)
            self.assertLessEqual(chest['y_max_pct'], 70.0)
            self.assertLess(chest['x_max_pct'], 85.0)
            self.assertTrue(warm['safe_zones']['card_zones'])
            fb = warm['face_box']
            for cz in warm['safe_zones']['card_zones']:
                self.assertFalse(pa._rects_overlap(cz, fb, margin=0.0), f'Card zone {cz} overlaps face {fb}')


class SpeechWorkerBackwardCompatTests(unittest.TestCase):
    def test_cli_parse_args_backward_compatible_and_opt_in_flags(self):
        legacy = sw.parse_args(['/path/to/clip.mp4', '/tmp/cache'])
        self.assertEqual(legacy.src, '/path/to/clip.mp4')
        self.assertEqual(legacy.folder, '/tmp/cache')
        self.assertIsNone(legacy.initial_prompt)
        self.assertFalse(legacy.force_align)

        upgraded = sw.parse_args([
            '/path/to/clip.mp4',
            '/tmp/cache',
            '--initial-prompt',
            'صادق ستوديو گال چان',
            '--force-align',
            '--align-language',
            'ar',
        ])
        self.assertEqual(upgraded.initial_prompt, 'صادق ستوديو گال چان')
        self.assertTrue(upgraded.force_align)
        self.assertEqual(upgraded.align_language, 'ar')

    def test_vad_windows_split_at_pauses_never_mid_word_at_25s(self):
        # Case A: Multiple VAD speech intervals split cleanly at VAD pause between 21.0 and 21.6
        intervals = [(0.5, 10.0), (10.3, 21.0), (21.6, 33.0)]
        wins = sw.build_vad_windows(intervals, duration=35.0)
        self.assertEqual(len(wins), 2)
        self.assertLessEqual(wins[0][1], 21.3)
        self.assertGreaterEqual(wins[1][0], 21.3)
        self.assertLessEqual(wins[0][1], wins[1][0])

        # Case B: Single continuous 38s VAD interval with a real silence dip at 23.0..23.4s while 25.0s is loud speech
        sr = 16000
        audio = _synth_tone_f32(
            38.0,
            sr,
            [
                (0.0, 22.95, 0.35, 160.0, 160.0),
                # Silence pause at 22.95..23.45s
                (23.45, 38.0, 0.35, 160.0, 160.0),
            ],
        )
        wins_audio = sw.build_vad_windows([(0.0, 38.0)], duration=38.0, audio=audio, sr=sr)
        self.assertEqual(len(wins_audio), 2)
        split_pt = wins_audio[0][1]
        self.assertGreaterEqual(split_pt, 22.90, f'Expected split inside 23.0-23.4s pause, got {split_pt}')
        self.assertLessEqual(split_pt, 23.50, f'Expected split inside 23.0-23.4s pause, got {split_pt}')
        self.assertEqual(wins_audio[1][0], split_pt)
        self.assertAlmostEqual(wins_audio[1][1], 38.0, places=2)

        # Case C: Safe max-duration fallback when audio is None
        wins_fallback = sw.build_vad_windows([(0.0, 62.0)], duration=62.0, audio=None)
        self.assertEqual(len(wins_fallback), 3)
        for a, b in wins_fallback:
            self.assertLessEqual(b - a, 28.5)

    def test_enrich_transcript_preserves_schema_and_speech_edit_compat(self):
        sr = 16000
        audio = _synth_tone_f32(
            2.6,
            sr,
            [
                (0.10, 0.45, 0.08, 150.0, 150.0),
                (0.60, 1.15, 0.70, 170.0, 240.0),
                (1.50, 2.00, 0.09, 145.0, 145.0),
            ],
        )
        raw = [{
            'start': 0.10,
            'end': 2.00,
            'text': 'هذا نظام للحجز',
            'avg_logprob': -0.2,
            'no_speech_prob': 0.01,
            'compression_ratio': 1.0,
            'words': [
                {'start': 0.10, 'end': 0.45, 'word': 'هذا', 'probability': 0.92},
                {'start': 0.60, 'end': 1.15, 'word': 'نظام', 'probability': 0.95},
                {'start': 1.50, 'end': 2.00, 'word': 'للحجز', 'probability': 0.88},
            ],
        }]
        good, bad = sw.clean_segments(raw, 0.0, 2.6, [(0.10, 2.00)])
        self.assertEqual(len(bad), 0)
        result = {
            'status': 'transcribed',
            'segments': good,
            'uncertain': bad,
            'engine': 'Silero VAD + MLX Whisper large-v3-turbo',
            'reviewed': False,
            'duration': 2.6,
            'speech_intervals': [(0.10, 2.00)],
            'coverage': 'full_audio',
            'language': 'ar',
        }
        with tempfile.TemporaryDirectory() as tmp:
            enriched = sw.enrich_transcript_with_prosody(
                result,
                audio,
                sr=sr,
                force_align=True,
                align_language='auto',
                data_dir=tmp,
            )

        # Backward-compatible fields intact + new prosody/alignment fields present
        self.assertEqual(enriched['status'], 'transcribed')
        self.assertEqual(enriched['text'], 'هذا نظام للحجز')
        self.assertFalse(enriched['alignment']['aligned'])
        self.assertEqual(enriched['alignment']['license'], 'Apache-2.0')
        self.assertIn('prosody_summary', enriched['prosody'])
        self.assertIn('emphasis_words', enriched['prosody'])
        self.assertIn('annotated_transcript', enriched['prosody'])
        w1 = enriched['segments'][0]['words'][1]
        self.assertIn('emphasis', w1)
        self.assertIn('pause_after', w1)
        self.assertEqual(w1['gap_type'], 'clause_boundary')
        self.assertEqual(w1['asr_probability'], 0.95)
        self.assertTrue(enriched['segments'][0]['needs_review'])

        # Zero regression with existing speech_edit.picks()
        picks = se.picks(enriched)
        self.assertEqual(picks['status'], 'transcribed')
        self.assertEqual(len(picks['candidates']), 1)
        self.assertEqual(picks['candidates'][0]['boundary'], 'words')


if __name__ == '__main__':
    unittest.main()
