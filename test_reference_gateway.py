"""Comprehensive unit & FFmpeg integration tests for Sadeq Studio's
Fast Reference Link Reverse-Engineering Gateway (`reference_gateway.py`).

Tests:
1. Real synthetic 1080x1920 30fps multi-cut video with 120 BPM beat audio +
   SFX spikes + overlaid Arabic/English titles -> full 7-layer pipeline.
2. Source media strictly read-only & all outputs confined under `<data_dir>`.
3. History helpers (`list_reference_analyses`, `load_reference_analysis`) +
   path-traversal refusal.
4. One-click `apply_reference_to_project()` compiling onto separate user
   project clips + Arabic transcripts -> 0-error editable Timeline v2 work,
   preserving `locked: true` layers, conflict tokens, brand-memory color
   precedence, and ZERO leakage of reference text/footage/claims.
5. Multi-source public link resolver (Pinterest oEmbed + embed.html, yt-dlp
   strict no-cookie flags & gated/CAPTCHA refusal, direct MP4 size-cap &
   credential refusal, and `keep_video=False` cache cleanup).
6. Graceful fallback when optional `vision_ocr` / `audio_forensics` modules
   are absent, plus CLI `--json` entrypoint verification.
"""
from __future__ import annotations

import hashlib
import io
import json
import math
import struct
import subprocess
import sys
import tempfile
import unittest
import wave
from pathlib import Path
from unittest import mock

from PIL import Image, ImageDraw

import reference_gateway as rg
import style_extractor as se
import style_packs as sp
import timeline_v2 as tv2


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as fh:
        for chunk in iter(lambda: fh.read(65536), b''):
            h.update(chunk)
    return h.hexdigest()


def _make_120bpm_wav(wav_path: Path, duration_sec: float = 6.0, sr: int = 16000) -> Path:
    """Synthesize a 120 BPM audio track with kicks every 0.50s, a 3.0s bass drop, and cut SFX spikes."""
    n_samples = int(round(duration_sec * sr))
    samples = [0.0] * n_samples

    # Continuous subtle warm ambient pad (music bed)
    for i in range(n_samples):
        t = i / float(sr)
        samples[i] += 0.055 * math.sin(2.0 * math.pi * 220.0 * t)
        samples[i] += 0.035 * math.sin(2.0 * math.pi * 330.0 * t)

    # 120 BPM kick drum hits every 0.50s (low-band punch <140 Hz)
    beat_t = 0.0
    while beat_t < duration_sec - 0.05:
        start_i = int(round(beat_t * sr))
        kick_len = int(round(0.11 * sr))
        for k in range(kick_len):
            idx = start_i + k
            if idx >= n_samples:
                break
            kt = k / float(sr)
            env = math.exp(-kt * 28.0)
            freq = 120.0 * math.exp(-kt * 16.0) + 48.0
            samples[idx] += 0.52 * env * math.sin(2.0 * math.pi * freq * kt)
        beat_t += 0.50

    # Bass drop swell at 3.0s
    drop_i = int(round(3.0 * sr))
    drop_len = int(round(0.32 * sr))
    for k in range(drop_len):
        idx = drop_i + k
        if idx >= n_samples:
            break
        kt = k / float(sr)
        env = math.exp(-kt * 7.0)
        samples[idx] += 0.55 * env * math.sin(2.0 * math.pi * 62.0 * kt)

    # Crisp high-frequency SFX pop/whoosh transients near 2.0s and 4.0s cuts
    for sfx_t in (1.98, 3.98):
        start_i = int(round(sfx_t * sr))
        sfx_len = int(round(0.075 * sr))
        for k in range(sfx_len):
            idx = start_i + k
            if idx >= n_samples:
                break
            kt = k / float(sr)
            env = math.sin(math.pi * (k / float(sfx_len))) * math.exp(-kt * 18.0)
            samples[idx] += 0.42 * env * (
                math.sin(2.0 * math.pi * 2600.0 * kt) + 0.6 * math.sin(2.0 * math.pi * 4200.0 * kt)
            )

    pcm = bytearray()
    for val in samples:
        clamped = max(-0.98, min(0.98, val))
        pcm.extend(struct.pack('<h', int(round(clamped * 32767.0))))

    with wave.open(str(wav_path), 'wb') as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(bytes(pcm))
    return wav_path


def _make_title_overlay_png(png_path: Path, width: int = 1080, height: int = 1920) -> Path:
    """Create a transparent RGBA PNG with a large upper hero title and smaller chest caption."""
    img = Image.new('RGBA', (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    hero_font = se._load_contact_sheet_font(128)
    chest_font = se._load_contact_sheet_font(54)

    # Upper-depth large hero title (y ~ 18%)
    draw.rectangle([120, 260, 960, 440], fill=(12, 14, 18, 170))
    draw.text((190, 285), 'DUBAI VILLA', fill=(245, 230, 184, 255), font=hero_font)

    # Smaller chest caption (y ~ 63%)
    draw.rectangle([200, 1180, 880, 1280], fill=(12, 14, 18, 185))
    draw.text((260, 1200), 'LUXURY WALK TOUR', fill=(255, 255, 255, 255), font=chest_font)

    img.save(png_path, format='PNG')
    return png_path


def _make_synthetic_reference_mp4(out_path: Path, scratch_dir: Path) -> Path:
    """Build a real 1080x1920 30fps 6.0s multi-cut reference MP4 with 120 BPM audio + overlaid titles."""
    wav_path = _make_120bpm_wav(scratch_dir / 'beat_120bpm.wav', duration_sec=6.0)
    title_png = _make_title_overlay_png(scratch_dir / 'ref_titles.png', width=1080, height=1920)

    # 3 distinct 2.0s scenes (hard cuts at 2.0s and 4.0s right on 120 BPM beats!)
    # Clean calm upper 35% headroom + strong inter-scene contrast & vivid moving accents
    filter_complex = (
        "color=c=0x101522:s=1080x1920:r=30:d=2.0[bg1];"
        "color=c=0xE8C47C:s=360x620:r=30:d=2.0[fg1];"
        "[bg1][fg1]overlay=x='80+t*260':y=820:shortest=1[s1];"
        "color=c=0x6A3B2E:s=1080x1920:r=30:d=2.0,drawbox=x=0:y=700:w=1080:h=1220:color=0xC48B56:t=fill[bg2];"
        "color=c=0x1D4ED8:s=360x540:r=30:d=2.0[fg2];"
        "[bg2][fg2]overlay=x='620-t*240':y=780:shortest=1[s2];"
        "color=c=0x0E221D:s=1080x1920:r=30:d=2.0,drawbox=x=0:y=920:w=1080:h=1000:color=0x1D5C4B:t=fill[bg3];"
        "color=c=0xF59E0B:s=380x560:r=30:d=2.0[fg3];"
        "[bg3][fg3]overlay=x='100+t*250':y=800:shortest=1[s3];"
        "[s1][s2][s3]concat=n=3:v=1:a=0[vid];"
        "[vid][1:v]overlay=0:0:shortest=1,format=yuv420p[vout]"
    )
    cmd = [
        'ffmpeg', '-y', '-hide_banner', '-loglevel', 'error',
        '-i', str(wav_path),
        '-loop', '1', '-t', '6.0', '-i', str(title_png),
        '-filter_complex', filter_complex,
        '-map', '[vout]',
        '-map', '0:a',
        '-c:v', 'libx264', '-preset', 'ultrafast', '-crf', '26',
        '-c:a', 'aac', '-b:a', '128k',
        '-shortest',
        str(out_path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=90)
    if proc.returncode != 0:
        raise RuntimeError(f'Failed to generate synthetic 1080x1920 test MP4: {proc.stderr}')
    return out_path


def _make_mock_user_project() -> dict:
    """Create a realistic mock Sadeq Studio user project with Arabic transcripts & distinct brand colors."""
    return {
        'id': 'a1b2c3d4e5f6',
        'name': 'مجمع النخيل السكني',
        'profile': {
            'colors': ['#0D2B24', '#FF6B2B'],
            'font': 'Alexandria',
            'pace': 'fast',
            'visual_rules': ['ألوان العلامة فقط'],
        },
        'project_memory': {
            'version': 1,
            'revision': 4,
            'learned': {'about': 'مشروع سكني في بغداد'},
            'overrides': {'style': 'حافظ على اللون البرتقالي #FF6B2B'},
            'notes': 'مشروع عقاري حقيقي',
        },
        'assets': [
            {'id': 'u1', 'name': 'baghdad_hook.mp4', 'path': '/nonexistent/u1.mp4', 'duration': 4.2},
            {'id': 'u2', 'name': 'baghdad_interior.mp4', 'path': '/nonexistent/u2.mp4', 'duration': 4.4},
        ],
        'video_analyses': {
            'u1': {
                'transcript': {
                    'status': 'transcribed',
                    'language': 'ar',
                    'duration': 4.2,
                    'words': [
                        {'text': 'شقق', 'start': 0.15, 'end': 0.55, 'emphasis': 0.50},
                        {'text': 'النخيل', 'start': 0.58, 'end': 1.10, 'emphasis': 0.92},
                        {'text': 'بأقوى', 'start': 1.15, 'end': 1.60, 'emphasis': 0.65},
                        {'text': 'موقع', 'start': 1.65, 'end': 2.10, 'emphasis': 0.45},
                        {'text': 'بخصم', 'start': 2.20, 'end': 2.70, 'emphasis': 0.60},
                        {'text': '40%', 'start': 2.75, 'end': 3.30, 'emphasis': 0.95},
                        {'text': 'للحجز', 'start': 3.35, 'end': 3.90, 'emphasis': 0.55},
                    ],
                    'prosody': {
                        'emphasis_words': [
                            {'text': 'النخيل', 'start': 0.58, 'emphasis': 0.92},
                            {'text': '40%', 'start': 2.75, 'emphasis': 0.95},
                        ],
                    },
                },
                'visual_anchors': {
                    'face_box': {'cx': 50.0, 'cy': 30.0, 'w': 26.0, 'h': 24.0},
                    'head_box': {'detected': True, 'cx': 0.50, 'cy': 0.28, 'width': 0.22, 'height': 0.22},
                },
            },
            'u2': {
                'transcript': {
                    'status': 'transcribed',
                    'language': 'ar',
                    'duration': 4.4,
                    'words': [
                        {'text': 'تشطيب', 'start': 0.20, 'end': 0.70, 'emphasis': 0.78},
                        {'text': 'فندقي', 'start': 0.74, 'end': 1.30, 'emphasis': 0.88},
                        {'text': 'وإطلالة', 'start': 1.40, 'end': 2.00, 'emphasis': 0.62},
                        {'text': 'مفتوحة', 'start': 2.05, 'end': 2.65, 'emphasis': 0.50},
                        {'text': 'تواصل', 'start': 2.90, 'end': 3.45, 'emphasis': 0.72},
                        {'text': 'ويانا', 'start': 3.50, 'end': 4.05, 'emphasis': 0.45},
                    ],
                },
                'visual_anchors': {
                    'face_box': {'cx': 50.0, 'cy': 31.0, 'w': 24.0, 'h': 22.0},
                },
            },
        },
    }


class _FakeHTTPResponse:
    def __init__(
        self,
        body: bytes,
        *,
        status: int = 200,
        headers: dict[str, str] | None = None,
        url: str = 'https://example.com/',
    ) -> None:
        self._buf = io.BytesIO(body)
        self.status = status
        self.headers = headers or {}
        self._url = url

    def read(self, n: int = -1) -> bytes:
        return self._buf.read(n)

    def geturl(self) -> str:
        return self._url

    def __enter__(self) -> '_FakeHTTPResponse':
        return self

    def __exit__(self, *args) -> None:
        self._buf.close()


class ReferenceGatewayEndToEndTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls._tmp.name)
        cls.media_dir = cls.root / 'readonly_media'
        cls.media_dir.mkdir()
        cls.scratch_dir = cls.root / 'gen_scratch'
        cls.scratch_dir.mkdir()
        cls.ref_mp4 = _make_synthetic_reference_mp4(
            cls.media_dir / 'luxury_ref_1080x1920.mp4',
            cls.scratch_dir,
        )
        cls.ref_sha_before = _sha256_file(cls.ref_mp4)
        cls.media_files_before = sorted(p.name for p in cls.media_dir.iterdir())

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    def test_full_7_layer_pipeline_history_and_apply_to_project(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            data_dir = Path(td) / 'sadeq_data'
            progress_events: list[dict] = []

            report = rg.analyze_reference(
                source=self.ref_mp4,
                data_dir=data_dir,
                name='Luxury Tour Reference',
                run_ocr=True,
                run_audio_dsp=True,
                run_asr=False,
                save_style_pack=True,
                respect_brand_memory=True,
                keep_video=False,
                progress_cb=lambda ev: progress_events.append(ev),
            )

            # 0. Source media strictly read-only (untouched & zero sibling writes)
            self.assertEqual(_sha256_file(self.ref_mp4), self.ref_sha_before)
            self.assertEqual(sorted(p.name for p in self.media_dir.iterdir()), self.media_files_before)
            self.assertGreaterEqual(len(progress_events), 4)
            self.assertEqual(progress_events[-1]['stage'], 'done')

            # 1. Layer 1: Probe & Pacing / Cuts
            self.assertEqual(report['schema_version'], rg.SCHEMA_VERSION)
            self.assertEqual(report['video']['width'], 1080)
            self.assertEqual(report['video']['height'], 1920)
            self.assertEqual(report['video']['aspect'], '9:16')
            self.assertAlmostEqual(report['video']['fps'], 30.0, delta=1.0)
            self.assertGreaterEqual(report['cuts_count'], 2)
            self.assertGreaterEqual(len(report['pacing']['cut_timestamps']), 2)
            self.assertGreater(report['pacing']['asl_sec'], 0.8)
            self.assertLess(report['pacing']['asl_sec'], 3.2)
            self.assertGreater(report['pacing']['hook_asl_sec'], 0.5)
            self.assertGreater(report['pacing']['climax_min_shot_sec'], 0.3)
            self.assertIn(report['pacing']['pacing_profile'], ('high_energy', 'editorial', 'calm_story'))
            self.assertGreater(report['pacing']['in_shot_motion_energy'], 0.0)

            # 2. Layer 2: Hook Strip, Contact Sheet, Color, Mood & Headroom
            hook_strip = Path(report['hook_strip_path'])
            contact_sheet = Path(report['contact_sheet_path'])
            analysis_file = Path(report['analysis_path'])
            self.assertTrue(hook_strip.is_file())
            self.assertTrue(contact_sheet.is_file())
            self.assertTrue(analysis_file.is_file())
            # All artifacts strictly inside <data_dir>/.render-cache/reference-gateway/
            self.assertIn(data_dir.resolve(), hook_strip.resolve().parents)
            self.assertIn(data_dir.resolve(), contact_sheet.resolve().parents)
            with Image.open(hook_strip) as himg:
                self.assertGreater(himg.width, 400)
                self.assertGreater(himg.height, 150)
            with Image.open(contact_sheet) as cimg:
                self.assertGreater(cimg.width, 400)
                self.assertGreater(cimg.height, 200)

            color = report['color']
            self.assertRegex(color['p5_hex'], r'^#[0-9A-F]{6}$')
            self.assertRegex(color['p95_hex'], r'^#[0-9A-F]{6}$')
            self.assertRegex(color['dominant_surface_hex'], r'^#[0-9A-F]{6}$')
            self.assertRegex(color['accent_hex'], r'^#[0-9A-F]{6}$')
            self.assertIn(color['mood'], ('dark_luxury', 'warm_editorial', 'clean_commercial'))
            self.assertIn('headroom', color)
            self.assertGreaterEqual(color['headroom']['headroom_calmness_score'], 0.0)
            self.assertLessEqual(color['headroom']['headroom_calmness_score'], 1.0)
            self.assertIsInstance(color['depth_canvas_suitable'], bool)

            # 3. Layer 3: OCR (real Apple Vision when available on macOS)
            ocr = report['ocr']
            self.assertIsInstance(ocr, dict)
            self.assertIn('detected_texts', ocr)
            self.assertIn('primary_script', ocr)
            self.assertIn('dominant_caption_zone', ocr)
            self.assertIn('has_hero_scale_contrast', ocr)
            self.assertIn('text_density_ratio', ocr)
            if ocr['available']:
                self.assertGreater(len(ocr['detected_texts']), 0)
                self.assertGreater(ocr['text_density_ratio'], 0.0)
                joined_ocr = ' '.join(
                    str(item.get('text', '')) for item in ocr['detected_texts']
                ).upper()
                self.assertTrue(
                    'DUBAI' in joined_ocr or 'VILLA' in joined_ocr or 'LUXURY' in joined_ocr,
                    f'Expected overlaid reference text in OCR output, got: {joined_ocr!r}',
                )

            # 4. Layer 4: Audio, Music, BPM, Beat-Sync & SFX
            audio = report['audio']
            self.assertTrue(audio['available'])
            self.assertTrue(audio['has_audio'])
            self.assertIsNotNone(audio['integrated_lufs'])
            self.assertIsNotNone(audio['bpm'])
            self.assertGreaterEqual(audio['bpm'], 105.0)
            self.assertLessEqual(audio['bpm'], 135.0)
            self.assertGreaterEqual(audio['beat_sync_ratio'], 0.5)
            self.assertIn(audio['cut_sync_mode'], ('beat_synced', 'hybrid_beat_and_clause', 'speech_clause_synced'))
            self.assertGreater(len(audio['sfx_events']), 0)

            # 5. Layer 5: Speech (skipped gracefully when run_asr=False)
            self.assertFalse(report['speech']['available'])
            self.assertEqual(report['speech']['status'], 'skipped')

            # 6. Layer 6: Archetype & Saved Custom Style Pack
            self.assertIn(report['archetype']['archetype'], rg.SUPPORTED_ARCHETYPES)
            saved_pack = report['saved_pack']
            self.assertIsNotNone(saved_pack)
            self.assertEqual(saved_pack['origin'], 'reference_gateway')
            self.assertTrue(saved_pack['respect_brand_memory'])
            pack_path = Path(saved_pack['pack_path'])
            self.assertTrue(pack_path.is_file())
            self.assertTrue(sp.has_style_pack(saved_pack['id'], data_dir=data_dir))
            loaded_pack = sp.get_style_pack(saved_pack['id'], data_dir=data_dir)
            self.assertGreaterEqual(loaded_pack['captions']['safe_y_pct'], 56.0)
            self.assertLessEqual(loaded_pack['captions']['safe_y_pct'], 70.0)
            self.assertAlmostEqual(loaded_pack['typography']['arabic_optical_scale'], 1.10)
            self.assertAlmostEqual(loaded_pack['typography']['line_height'], 1.42)

            # 7. Layer 7: Clone Blueprint & Arabic Forensic Summary
            bp = report['clone_blueprint']
            for req_key in (
                'style_pack',
                'caption_theme',
                'camera_mode',
                'transition_mix',
                'target_asl_sec',
                'sfx_cadence',
                'auto_velocity_sfx',
                'depth_hook_enabled',
                'film_finish',
                'filming_tips_ar',
            ):
                self.assertIn(req_key, bp)
            self.assertGreater(len(bp['filming_tips_ar']), 0)
            self.assertIn('تحليل الفيديو المرجعي', report['summary_ar'])
            self.assertIn('خطة التطبيق', report['summary_ar'])

            # 8. History Helpers: list_reference_analyses & load_reference_analysis
            # Add a corrupt sibling dir to verify graceful skipping
            corrupt_dir = rg.gateway_cache_dir(data_dir) / 'corrupt-entry'
            corrupt_dir.mkdir(parents=True, exist_ok=True)
            (corrupt_dir / 'analysis.json').write_text('{bad json', encoding='utf-8')

            history = rg.list_reference_analyses(data_dir)
            self.assertEqual(len(history), 1)
            self.assertEqual(history[0]['ref_id'], report['ref_id'])
            self.assertEqual(history[0]['style_pack_id'], saved_pack['id'])

            reloaded = rg.load_reference_analysis(data_dir, report['ref_id'])
            self.assertEqual(reloaded['ref_id'], report['ref_id'])
            self.assertEqual(reloaded['saved_pack']['id'], saved_pack['id'])

            with self.assertRaises(ValueError):
                rg.load_reference_analysis(data_dir, '../escape')
            with self.assertRaises(FileNotFoundError):
                rg.load_reference_analysis(data_dir, 'nonexistent_ref_123')

            # 9. One-Click Apply onto Separate User Project Clips + Arabic Transcript
            user_project = _make_mock_user_project()
            locked_layer = {
                'id': 'manual_lock_01',
                'type': 'text',
                'name': 'شعار يدوي مقفول',
                'text': 'مجمع النخيل',
                'start': 0.0,
                'end': 3.0,
                'x': 22.0,
                'y': 14.0,
                'width': 30.0,
                'font': 'Alexandria',
                'fontSize': 34,
                'color': '#FFFFFF',
                'locked': True,
            }
            existing_work = {
                'work_id': 'abcdef123456',
                'memory_revision': 4,
                'base_fingerprint': 'fp_base_001',
                'asset_fingerprints': {'u1': 'fp_u1', 'u2': 'fp_u2'},
                'layers': [locked_layer],
            }

            applied = rg.apply_reference_to_project(
                ref_id_or_analysis=report['ref_id'],
                project=user_project,
                asset_ids=['u1', 'u2'],
                data_dir=data_dir,
                aspect='9:16',
                existing_work=existing_work,
                custom_kicker='عقارات بغداد',
            )

            self.assertTrue(applied['ok'])
            work = applied['work']
            v2_check = tv2.check_work_v2(work)
            self.assertTrue(v2_check['ok'], f'Compiled work had validation errors: {v2_check["errors"]}')
            self.assertEqual(work['schema_version'], tv2.SCHEMA_VERSION)
            self.assertEqual(work['style_pack'], saved_pack['id'])
            self.assertEqual(work['ratio'], '9:16')

            # Grounding guarantees: ONLY user's assets & words, NEVER reference text/footage!
            used_assets = {c['asset'] for c in work['timeline']}
            self.assertEqual(used_assets, {'u1', 'u2'})
            self.assertFalse(applied['grounding']['reference_speech_copied'])
            self.assertFalse(applied['grounding']['reference_footage_copied'])

            # Captions populated from user's real Arabic transcript
            phrases = work['caption_track']['phrases']
            self.assertGreater(len(phrases), 0)
            all_caption_text = ' '.join(p['text'] for p in phrases)
            self.assertIn('النخيل', all_caption_text)
            self.assertIn('40%', all_caption_text)
            self.assertNotIn('DUBAI', all_caption_text.upper())
            self.assertNotIn('VILLA', all_caption_text.upper())

            # No reference OCR text leaked into any layer!
            all_layer_blob = json.dumps(work['layers'], ensure_ascii=False).upper()
            self.assertNotIn('DUBAI', all_layer_blob)
            self.assertNotIn('VILLA', all_layer_blob)
            self.assertNotIn('LUXURY WALK', all_layer_blob)

            # Brand-memory color precedence strictly honored (#FF6B2B overrides reference palette)
            self.assertEqual(applied['grounding']['brand_palette_source'], 'project_memory')
            self.assertEqual(work['profile_colors'][1], '#FF6B2B')
            self.assertEqual(work['caption_track']['emphasisColor'], '#FF6B2B')

            # Locked layer and all 4 conflict tokens preserved verbatim
            self.assertTrue(any(l.get('id') == 'manual_lock_01' and l.get('locked') is True for l in work['layers']))
            self.assertEqual(work['work_id'], 'abcdef123456')
            self.assertEqual(work['memory_revision'], 4)
            self.assertEqual(work['base_fingerprint'], 'fp_base_001')
            self.assertEqual(work['asset_fingerprints'], {'u1': 'fp_u1', 'u2': 'fp_u2'})

    def test_optional_module_import_fallbacks_never_crash(self) -> None:
        """Even if both vision_ocr and audio_forensics are missing, pipeline completes cleanly."""
        with tempfile.TemporaryDirectory() as td:
            data_dir = Path(td) / 'sadeq_data'
            with mock.patch.object(rg, '_load_optional_module', return_value=None):
                report = rg.analyze_reference(
                    source=self.ref_mp4,
                    data_dir=data_dir,
                    name='Fallback Mode Reference',
                    run_ocr=True,
                    run_audio_dsp=True,
                    run_asr=False,
                    save_style_pack=True,
                )

            self.assertFalse(report['ocr']['available'])
            self.assertEqual(report['audio']['engine'], 'gateway_stdlib_fallback')
            self.assertTrue(report['audio']['has_audio'])
            self.assertIsNotNone(report['audio']['bpm'])
            self.assertGreaterEqual(report['audio']['bpm'], 105.0)
            self.assertLessEqual(report['audio']['bpm'], 135.0)
            self.assertIsNotNone(report['saved_pack'])
            self.assertTrue(Path(report['hook_strip_path']).is_file())
            self.assertTrue(Path(report['contact_sheet_path']).is_file())

    def test_cli_json_output(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            data_dir = Path(td) / 'cli_data'
            proc = subprocess.run(
                [
                    sys.executable,
                    str(rg.ROOT / 'reference_gateway.py'),
                    str(self.ref_mp4),
                    '--data-dir', str(data_dir),
                    '--name', 'CLI Test Ref',
                    '--no-asr',
                    '--json',
                ],
                capture_output=True,
                text=True,
                timeout=90,
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr)
            parsed = json.loads(proc.stdout)
            self.assertEqual(parsed['name'], 'CLI Test Ref')
            self.assertGreaterEqual(parsed['cuts_count'], 2)
            self.assertIsNotNone(parsed['saved_pack'])


class LinkResolverAndSafetyTests(unittest.TestCase):
    def test_pinterest_oembed_resolve_and_keep_video_false_cleanup(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            data_dir = root / 'data'
            scratch = root / 'scratch'
            scratch.mkdir()
            sample_mp4 = _make_synthetic_reference_mp4(scratch / 'pin_sample.mp4', scratch)
            mp4_bytes = sample_mp4.read_bytes()

            oembed_payload = json.dumps({
                'title': 'Luxury Villa Reel',
                'author_name': 'Studio Creator',
                'url': 'https://www.pinterest.com/pin/1147010598889097231/',
                'html': '<iframe src="https://assets.pinterest.com/ext/embed.html?id=1147010598889097231"></iframe>',
            }).encode('utf-8')
            embed_html = (
                '<html><script>{"video_list":{"V_720P":{"url":"https:\\/\\/v1.pinimg.com\\/videos\\/mc\\/720p\\/ab\\/cd\\/ef\\/sample.mp4"}}}</script></html>'
            ).encode('utf-8')

            seen_urls: list[str] = []

            def fake_open(url: str, *, timeout: int = 25, accept: str = '*/*', method: str = 'GET'):
                seen_urls.append(url)
                if 'pin.it/' in url:
                    return _FakeHTTPResponse(b'', url='https://www.pinterest.com/pin/1147010598889097231/')
                if 'pinterest.com/oembed.json' in url:
                    return _FakeHTTPResponse(oembed_payload, headers={'Content-Type': 'application/json'})
                if 'assets.pinterest.com/ext/embed.html?id=1147010598889097231&src=oembed' in url:
                    return _FakeHTTPResponse(embed_html, headers={'Content-Type': 'text/html'})
                if 'v1.pinimg.com/videos/mc/720p/' in url:
                    return _FakeHTTPResponse(
                        mp4_bytes,
                        headers={'Content-Type': 'video/mp4', 'Content-Length': str(len(mp4_bytes))},
                    )
                raise AssertionError(f'Unexpected URL requested: {url}')

            with mock.patch.object(rg, '_open_public_url', side_effect=fake_open):
                report = rg.analyze_reference(
                    source='https://pin.it/abc12345',
                    data_dir=data_dir,
                    run_ocr=False,
                    run_audio_dsp=True,
                    run_asr=False,
                    save_style_pack=True,
                    keep_video=False,
                )

            self.assertTrue(any('pinterest.com/oembed.json' in u for u in seen_urls))
            self.assertTrue(any('assets.pinterest.com/ext/embed.html?id=1147010598889097231&src=oembed' in u for u in seen_urls))
            self.assertEqual(report['source']['platform'], 'pinterest')
            self.assertEqual(report['source']['kind'], 'pinterest_oembed')
            self.assertIsNone(report['source']['kept_video_path'])
            # Downloaded temp source_ref.mp4 cleaned up while sheets & analysis.json remain!
            ref_dir = Path(report['analysis_path']).parent
            self.assertFalse((ref_dir / 'source_ref.mp4').exists())
            self.assertTrue((ref_dir / 'analysis.json').is_file())
            self.assertTrue((ref_dir / 'hook_strip.png').is_file())
            self.assertTrue((ref_dir / 'contact_sheet.png').is_file())

    def test_pinterest_js_shell_embed_falls_back_to_public_pin_page_relay_video(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            data_dir = root / 'data'
            scratch = root / 'scratch'
            scratch.mkdir()
            sample_mp4 = _make_synthetic_reference_mp4(scratch / 'pin_relay.mp4', scratch)
            mp4_bytes = sample_mp4.read_bytes()

            pin_id = '1141521836848622932'
            oembed_payload = json.dumps({
                'title': 'Modern Relay Video Pin',
                'author_name': 'Creator Studio',
                'url': f'https://www.pinterest.com/pin/{pin_id}/',
                'html': f'<iframe src="https://assets.pinterest.com/ext/embed.html?id={pin_id}"></iframe>',
            }).encode('utf-8')
            embed_shell = b'<html><body><script src="https://assets.pinterest.com/js/embed.js"></script></body></html>'
            public_pin_html = (
                '<html>'
                '<script>{"relatedPin":"999999999999","v720P":{"url":"https://v1.pinimg.com/videos/iht/expMp4/00/00/00/wrong_related_720w.mp4"}}</script>'
                f'<script data-relay-completed-request="true">{{"pin_id":"{pin_id}","v720P":{{"url":"https://v1.pinimg.com/videos/iht/expMp4/55/aa/20/target_pin_720w.mp4"}}}}</script>'
                '</html>'
            ).encode('utf-8')

            seen_urls: list[str] = []

            def fake_open(url: str, *, timeout: int = 25, accept: str = '*/*', method: str = 'GET'):
                seen_urls.append(url)
                if 'pinterest.com/oembed.json' in url:
                    return _FakeHTTPResponse(oembed_payload, headers={'Content-Type': 'application/json'})
                if f'assets.pinterest.com/ext/embed.html?id={pin_id}&src=oembed' in url:
                    return _FakeHTTPResponse(embed_shell, headers={'Content-Type': 'text/html'})
                if url == f'https://www.pinterest.com/pin/{pin_id}/':
                    return _FakeHTTPResponse(public_pin_html, headers={'Content-Type': 'text/html'})
                if 'target_pin_720w.mp4' in url:
                    return _FakeHTTPResponse(
                        mp4_bytes,
                        headers={'Content-Type': 'video/mp4', 'Content-Length': str(len(mp4_bytes))},
                    )
                raise AssertionError(f'Unexpected URL requested: {url}')

            with mock.patch.object(rg, '_open_public_url', side_effect=fake_open):
                res = rg.resolve_reference_source(f'https://www.pinterest.com/pin/{pin_id}/', data_dir, slug='pin_relay_test')

            self.assertEqual(res['platform'], 'pinterest')
            self.assertEqual(res['metadata']['resolved_via'], 'public_pin_page')
            self.assertTrue(Path(res['video_path']).is_file())
            self.assertTrue(any('target_pin_720w.mp4' in u for u in seen_urls))
            self.assertFalse(any('wrong_related_720w.mp4' in u for u in seen_urls))

    def test_pinterest_image_only_pin_returns_honest_bilingual_error(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            data_dir = Path(td) / 'data'
            oembed_payload = json.dumps({
                'title': 'Static Architecture Photo',
                'url': 'https://www.pinterest.com/pin/999888777666/',
            }).encode('utf-8')
            embed_html = b'<html><body><img src="https://i.pinimg.com/736x/photo.jpg"/></body></html>'

            def fake_open(url: str, **kwargs):
                if 'oembed.json' in url:
                    return _FakeHTTPResponse(oembed_payload, headers={'Content-Type': 'application/json'})
                return _FakeHTTPResponse(embed_html, headers={'Content-Type': 'text/html'})

            with mock.patch.object(rg, '_open_public_url', side_effect=fake_open):
                with self.assertRaises(rg.ReferenceSourceError) as ctx:
                    rg.resolve_reference_source('https://www.pinterest.com/pin/999888777666/', data_dir)
            self.assertEqual(ctx.exception.code, 'pinterest_no_video')
            self.assertIn('بنترست', ctx.exception.message_ar)
            self.assertIn('Pinterest', ctx.exception.message_en)

    def test_ytdlp_strict_no_cookie_flags_and_gated_refusal(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            data_dir = Path(td) / 'data'
            captured_cmds: list[list[str]] = []

            def fake_run_ok(cmd, **kwargs):
                captured_cmds.append(list(cmd))
                out_idx = cmd.index('-o') + 1
                out_mp4 = Path(cmd[out_idx].replace('%(ext)s', 'mp4'))
                out_mp4.parent.mkdir(parents=True, exist_ok=True)
                out_mp4.write_bytes(b'\x00\x00\x00\x18ftypmp42')
                return subprocess.CompletedProcess(cmd, 0, '', '')

            with mock.patch.object(rg.shutil, 'which', return_value='/usr/local/bin/yt-dlp'), \
                 mock.patch.object(rg.subprocess, 'run', side_effect=fake_run_ok):
                res = rg.resolve_reference_source('https://www.youtube.com/shorts/dQw4w9WgXcQ', data_dir, slug='yt_test')

            self.assertEqual(res['platform'], 'youtube_shorts')
            cmd = captured_cmds[0]
            self.assertIn('--no-cookies', cmd)
            self.assertIn('--no-cookies-from-browser', cmd)
            self.assertIn('--no-playlist', cmd)
            self.assertIn('bv*[height<=1080][ext=mp4]+ba[ext=m4a]/b[height<=1080][ext=mp4]/b', cmd)

            # Gated / CAPTCHA / private refusal
            def fake_run_gated(cmd, **kwargs):
                return subprocess.CompletedProcess(cmd, 1, '', 'ERROR: Sign in to confirm you are not a bot (CAPTCHA)')

            with mock.patch.object(rg.shutil, 'which', return_value='/usr/local/bin/yt-dlp'), \
                 mock.patch.object(rg.subprocess, 'run', side_effect=fake_run_gated):
                with self.assertRaises(rg.ReferenceSourceError) as ctx:
                    rg.resolve_reference_source('https://www.youtube.com/watch?v=private123', data_dir, slug='yt_gated')
            self.assertEqual(ctx.exception.code, 'gated_url')

    def test_direct_url_size_cap_and_credential_refusal(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            data_dir = Path(td) / 'data'
            # Refuse embedded credentials
            with self.assertRaises(rg.ReferenceSourceError) as cred_ctx:
                rg.resolve_reference_source('https://user:pass@example.com/clip.mp4', data_dir)
            self.assertEqual(cred_ctx.exception.code, 'auth_refused')

            # Refuse direct MP4 > 250 MB via Content-Length
            huge_resp = _FakeHTTPResponse(
                b'',
                headers={'Content-Type': 'video/mp4', 'Content-Length': str(300 * 1024 * 1024)},
            )
            with mock.patch.object(rg, '_open_public_url', return_value=huge_resp):
                with self.assertRaises(rg.ReferenceSourceError) as size_ctx:
                    rg.resolve_reference_source('https://cdn.example.com/huge_clip.mp4', data_dir)
            self.assertEqual(size_ctx.exception.code, 'file_too_large')


if __name__ == '__main__':
    unittest.main()
