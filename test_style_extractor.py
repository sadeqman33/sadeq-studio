"""Comprehensive unit & FFmpeg integration tests for Sadeq Studio's
12 Original Style Packs, Custom Style Pack Persistence, and Reference Video
Style Extractor (`style_extractor.py`).
"""
from __future__ import annotations

import hashlib
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image

import style_compiler as sc
import style_extractor as se
import style_packs as sp


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as fh:
        for chunk in iter(lambda: fh.read(65536), b''):
            h.update(chunk)
    return h.hexdigest()


def _make_synthetic_multiscene_mp4(out_path: Path, *, bright: bool = False) -> Path:
    """Create a real multi-scene colored MP4 with hard cuts and smooth in-shot motion via FFmpeg."""
    if not bright:
        # 3 distinct dark moody scenes (1.6s each = 4.8s, 2 hard cuts at 1.6s & 3.2s)
        # with smooth animated overlay motion and vivid color accents
        vf = (
            "color=c=0x0E1525:s=360x640:r=30:d=1.6[bg1];"
            "color=c=0xF59E0B:s=110x300:r=30:d=1.6[fg1];"
            "[bg1][fg1]overlay=x='20+t*130':y=140:shortest=1[s1];"
            "color=c=0x381D2B:s=360x640:r=30:d=1.6,drawbox=x=0:y=0:w=360:h=260:color=0x7C2D48:t=fill[bg2];"
            "color=c=0x22D3EE:s=130x220:r=30:d=1.6[fg2];"
            "[bg2][fg2]overlay=x='210-t*120':y=280:shortest=1[s2];"
            "color=c=0x0B1E1A:s=360x640:r=30:d=1.6,drawbox=x=0:y=380:w=360:h=260:color=0x164E3F:t=fill[bg3];"
            "color=c=0xF95738:s=120x280:r=30:d=1.6[fg3];"
            "[bg3][fg3]overlay=x='30+t*125':y=90:shortest=1[s3];"
            "[s1][s2][s3]concat=n=3:v=1:a=0,format=yuv420p"
        )
    else:
        # 2 bright editorial scenes (2.4s each = 4.8s, 1 hard cut at 2.4s) with gentle pan
        vf = (
            "color=c=0xF4EFE6:s=360x640:r=30:d=2.4,drawbox=x=0:y=0:w=360:h=200:color=0xE6DFD2:t=fill[bg1];"
            "color=c=0xC85A32:s=90x180:r=30:d=2.4[fg1];"
            "[bg1][fg1]overlay=x='40+t*45':y=240:shortest=1[s1];"
            "color=c=0xC2D4E4:s=360x640:r=30:d=2.4,drawbox=x=0:y=380:w=360:h=260:color=0x8EAEC8:t=fill[bg2];"
            "color=c=0x1E56A0:s=110x160:r=30:d=2.4[fg2];"
            "[bg2][fg2]overlay=x='210-t*45':y=120:shortest=1[s2];"
            "[s1][s2]concat=n=2:v=1:a=0,format=yuv420p"
        )

    cmd = [
        'ffmpeg', '-y', '-hide_banner', '-loglevel', 'error',
        '-f', 'lavfi', '-i', vf,
        '-c:v', 'libx264', '-preset', 'ultrafast', '-crf', '23',
        '-pix_fmt', 'yuv420p',
        str(out_path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    if proc.returncode != 0:
        raise RuntimeError(f'Failed to generate synthetic test MP4: {proc.stderr}')
    return out_path


def _sample_transcript() -> dict:
    return {
        'a1': {
            'words': [
                {'text': 'التصميم', 'start': 0.20, 'end': 0.65, 'emphasis': 0.55},
                {'text': 'الذكي', 'start': 0.68, 'end': 1.10, 'emphasis': 0.90},
                {'text': 'يفرق', 'start': 1.15, 'end': 1.55, 'emphasis': 0.40},
                {'text': 'بأول', 'start': 1.58, 'end': 1.90, 'emphasis': 0.35},
                {'text': '2s', 'start': 1.92, 'end': 2.35, 'emphasis': 0.85},
                {'text': 'من', 'start': 2.38, 'end': 2.55, 'emphasis': 0.15},
                {'text': 'الفيديو', 'start': 2.58, 'end': 3.15, 'emphasis': 0.68},
            ],
        },
    }


class NewBuiltinStylePacksTests(unittest.TestCase):
    def test_three_new_builtin_packs_schema_fonts_and_compiler_support(self):
        new_ids = (
            'hairline-editorial',
            'documentary-depth',
            'device-showcase',
            'realestate-speedramp',
            'walktalk-gold-depth',
            'luxury-serif-authority',
        )
        all_ids = [row['id'] for row in sp.list_style_packs()]
        self.assertEqual(len(all_ids), 12)
        for pid in new_ids:
            self.assertIn(pid, all_ids)
            pack = sp.get_style_pack(pid)
            self.assertFalse(pack['custom'])
            self.assertEqual(pack['origin'], 'builtin')
            self.assertTrue(pack['respect_brand_memory'])
            # Safe zone & Arabic RTL guardrails
            self.assertGreaterEqual(pack['captions']['safe_y_pct'], 56.0)
            self.assertLessEqual(pack['captions']['safe_y_pct'], 70.0)
            self.assertEqual(pack['captions']['safe_x_max_pct'], 85.0)
            self.assertLessEqual(pack['captions']['x_pct'] + pack['captions']['max_width_pct'] / 2.0, 85.0)
            self.assertAlmostEqual(pack['typography']['arabic_optical_scale'], 1.10)
            self.assertAlmostEqual(pack['typography']['line_height'], 1.42)
            self.assertTrue(pack['typography']['whole_word_only'])
            self.assertTrue(pack['typography']['isolation'])
            # Verified locally installed Arabic + English fonts
            self.assertTrue(Path(pack['resolved_fonts']['display']['path']).is_file())
            self.assertTrue(Path(pack['resolved_fonts']['caption']['path']).is_file())
            self.assertTrue(Path(pack['resolved_fonts']['latin']['path']).is_file())

        # Specific pack traits
        hairline = sp.get_style_pack('hairline-editorial')
        self.assertEqual(hairline['captions']['theme'], 'chest_whisper')
        self.assertEqual(hairline['motion']['spring_preset'], 'editorial_settle')
        self.assertIn('hairline_frame', hairline['signature_macros'])

        doc_depth = sp.get_style_pack('documentary-depth')
        self.assertEqual(doc_depth['motion']['default_transition']['type'], 'rackFocus')
        self.assertAlmostEqual(doc_depth['motion']['default_camera']['driftAmp'], 0.30)
        self.assertTrue(doc_depth['surface']['head_gap_kashida'])
        self.assertTrue(doc_depth['surface']['depth_behind_subject'])

        device_pack = sp.get_style_pack('device-showcase')
        self.assertIn('device_mockup', device_pack['signature_macros'])
        self.assertTrue(device_pack['audio_mix']['velocity_sfx'])

        # Compile cleanly through style_compiler.compile_edit_spec() for ALL 3 new packs
        transcripts = _sample_transcript()
        brand_mem = {'profile': {'colors': ['#10141A', '#E07A3F']}}
        media_analysis = {
            'a1': {
                'face_box': {'cx': 50.0, 'cy': 30.0, 'w': 26.0, 'h': 24.0},
                'head_box': {'detected': True, 'cx': 0.50, 'cy': 0.30, 'width': 0.24, 'height': 0.24},
            },
        }

        spec_hairline = {
            'style_pack': 'hairline-editorial',
            'aspect': '9:16',
            'clips': [{'id': 'c1', 'asset': 'a1', 'start': 0.0, 'end': 5.0}],
            'captions': {'enabled': True, 'source': 'aligned_transcript'},
            'beats': [
                {'id': 'hf1', 'macro': 'hairline_frame', 'at': 0.5, 'duration': 2.4, 'kicker': 'تحريري', 'headline': 'الإيقاع الهادئ', 'subtitle': '1px إطار هندسي'},
            ],
        }
        out_hf = sc.compile_edit_spec(spec_hairline, project_memory=brand_mem, aligned_transcripts=transcripts)
        self.assertEqual(out_hf['style_pack'], 'hairline-editorial')
        hf_layer = next(l for l in out_hf['layers'] if l['type'] == 'hairlineFrame')
        self.assertTrue(hf_layer['cornerTicks'])
        self.assertEqual(hf_layer['accentColor'], '#E07A3F')

        spec_doc = {
            'style_pack': 'documentary-depth',
            'aspect': '9:16',
            'clips': [{'id': 'c1', 'asset': 'a1', 'start': 0.0, 'end': 5.0}],
            'captions': {'enabled': True, 'source': 'aligned_transcript'},
            'beats': [
                {'id': 'dh1', 'macro': 'depth_hook_title', 'at_clip': 'c1', 'offset': 0.2, 'duration': 2.2, 'headline': 'الاحتراف'},
            ],
        }
        out_doc = sc.compile_edit_spec(spec_doc, project_memory=brand_mem, aligned_transcripts=transcripts, media_analysis=media_analysis)
        dh_layer = next(l for l in out_doc['layers'] if l['type'] == 'depthTitle')
        self.assertTrue(dh_layer['headGap'])
        self.assertEqual(dh_layer['headBox']['cx'], 0.5)
        self.assertEqual(dh_layer['zPlane'], 'behind_subject')

        spec_dev = {
            'style_pack': 'device-showcase',
            'aspect': '9:16',
            'clips': [{'id': 'c1', 'asset': 'a1', 'start': 0.0, 'end': 5.0}],
            'captions': {'enabled': True, 'source': 'aligned_transcript'},
            'beats': [
                {'id': 'dm1', 'macro': 'device_mockup', 'at': 0.4, 'duration': 2.5, 'device': 'phone', 'title': 'لوحة التحكم', 'value': '+140%', 'label': 'نمو شهري'},
            ],
        }
        out_dev = sc.compile_edit_spec(spec_dev, project_memory=brand_mem, aligned_transcripts=transcripts)
        dm_layer = next(l for l in out_dev['layers'] if l['type'] == 'deviceMockup')
        self.assertEqual(dm_layer['device'], 'phone')
        self.assertTrue(out_dev['autoVelocitySfx'])
        self.assertTrue(out_dev['audio_tracks']['autoVelocitySfx'])

        # Compile promoted luxury craft packs (#10-#12) + verify brand override & alias fallback
        for promoted_id, legacy_alias, expected_transition in (
            ('realestate-speedramp', 'custom-realestate-speedramp', 'whipLeft'),
            ('walktalk-gold-depth', 'custom-walktalk-gold-depth', 'lightLeak'),
            ('luxury-serif-authority', 'custom-luxury-serif-authority', 'rackFocus'),
        ):
            self.assertTrue(sp.has_style_pack(promoted_id))
            self.assertTrue(sp.has_style_pack(legacy_alias))
            self.assertEqual(sp.get_style_pack(legacy_alias)['id'], promoted_id)
            spec_p = {
                'style_pack': promoted_id,
                'aspect': '9:16',
                'clips': [
                    {'id': 'c1', 'asset': 'a1', 'start': 0.0, 'end': 2.5},
                    {'id': 'c2', 'asset': 'a1', 'start': 2.5, 'end': 5.0},
                ],
                'captions': {'enabled': True, 'source': 'aligned_transcript'},
                'beats': [
                    {'id': 'dh_p', 'macro': 'depth_hook_title', 'at_clip': 'c1', 'offset': 0.1, 'duration': 2.0, 'headline': 'الفخامة'},
                    {'id': 'st_p', 'macro': 'glass_stat_card', 'at': 3.0, 'duration': 1.8, 'value': '$980/m²', 'label': 'سعر المتر'},
                ],
            }
            out_p = sc.compile_edit_spec(spec_p, project_memory=brand_mem, aligned_transcripts=transcripts, media_analysis=media_analysis)
            self.assertEqual(out_p['style_pack'], promoted_id)
            self.assertEqual(out_p['profile_colors'], ['#10141A', '#E07A3F'])
            self.assertEqual(out_p['caption_track']['emphasisColor'], '#E07A3F')
            self.assertEqual(out_p['timeline'][0]['transitionOut']['type'], expected_transition)
            dh_p = next(l for l in out_p['layers'] if l['type'] == 'depthTitle')
            self.assertTrue(dh_p['headGap'])
            self.assertEqual(dh_p['zPlane'], 'behind_subject')


class CustomStylePackPersistenceTests(unittest.TestCase):
    def test_save_load_guardrails_corrupt_skip_and_delete_protection(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp) / 'studio_data'
            # Save pack with intentionally out-of-bounds values to verify guardrail clamping
            raw_custom = {
                'id': '../My Custom!! Pack',
                'name_en': 'My Custom Pack',
                'name_ar': 'ستايل مخصص',
                'typography': {
                    'arabic_optical_scale': 0.5,  # must be enforced to 1.10
                    'line_height': 0.9,           # must be enforced to 1.42
                    'whole_word_only': False,     # must be enforced to True
                    'isolation': False,           # must be enforced to True
                    'display_weight': 800,
                    'caption_weight': 400,
                    'emphasis_weight': 800,
                },
                'captions': {
                    'theme': 'invalid_theme',
                    'safe_y_pct': 92.0,           # must clamp to 70.0
                    'x_pct': 82.0,                # must clamp so right edge <= 85.0
                    'max_width_pct': 76.0,
                    'max_words_per_chunk': 9,     # must clamp to 4
                },
                'surface': {'mode': 'clean_translucent'},
                'motion': {'spring_preset': 'snappy_card', 'default_camera': {'mode': 'pushIn'}},
                'pacing_guardrails': {'silence_clamp_ms': [20, 900]},
                'audio_mix': {'sfx_headroom_db': -3.0},
            }
            saved = sp.save_custom_style_pack(data_dir, raw_custom)
            self.assertEqual(saved['id'], 'custom-my-custom-pack')
            saved_file = data_dir / 'style-packs' / 'custom-my-custom-pack.json'
            self.assertTrue(saved_file.is_file())

            # Guardrails enforced
            self.assertEqual(saved['captions']['safe_y_pct'], 70.0)
            self.assertLessEqual(saved['captions']['x_pct'] + saved['captions']['max_width_pct'] / 2.0, 85.0)
            self.assertEqual(saved['captions']['max_words_per_chunk'], 4)
            self.assertAlmostEqual(saved['typography']['arabic_optical_scale'], 1.10)
            self.assertAlmostEqual(saved['typography']['line_height'], 1.42)
            self.assertTrue(saved['typography']['whole_word_only'])
            self.assertTrue(saved['typography']['isolation'])
            self.assertEqual(saved['pacing_guardrails']['silence_clamp_ms'], [180, 240])
            self.assertEqual(saved['audio_mix']['sfx_headroom_db'], -18.0)

            # Write a corrupt JSON beside it -> load_custom_style_packs must skip gracefully
            (data_dir / 'style-packs' / 'broken.json').write_text('{not valid json', encoding='utf-8')
            (data_dir / 'style-packs' / 'not_a_pack.json').write_text('{"foo": 1}', encoding='utf-8')

            loaded = sp.load_custom_style_packs(data_dir)
            self.assertEqual(list(loaded.keys()), ['custom-my-custom-pack'])

            # Without data_dir -> only 12 built-ins; with data_dir -> 13 packs
            self.assertEqual(len(sp.list_style_packs()), 12)
            with_custom = sp.list_style_packs(data_dir=data_dir)
            self.assertEqual(len(with_custom), 13)
            self.assertIn('custom-my-custom-pack', [p['id'] for p in with_custom])

            # Refuses to overwrite or delete built-in packs (including promoted #10-#12)
            for protected_id in ('glass-clarity', 'realestate-speedramp', 'walktalk-gold-depth', 'luxury-serif-authority'):
                with self.assertRaises(ValueError):
                    sp.save_custom_style_pack(data_dir, {**raw_custom, 'id': protected_id})
                with self.assertRaises(ValueError):
                    sp.delete_custom_style_pack(data_dir, protected_id)
            with self.assertRaises(ValueError):
                sp.delete_custom_style_pack(data_dir, '../escape')

            # Rejects incomplete custom pack missing required sections
            with self.assertRaises(ValueError):
                sp.save_custom_style_pack(data_dir, {'name_en': 'Incomplete'})

            # Delete custom pack works cleanly
            self.assertTrue(sp.delete_custom_style_pack(data_dir, 'custom-my-custom-pack'))
            self.assertFalse(saved_file.exists())
            self.assertFalse(sp.delete_custom_style_pack(data_dir, 'custom-my-custom-pack'))
            self.assertEqual(len(sp.list_style_packs(data_dir=data_dir)), 12)


class StyleExtractorIntegrationTests(unittest.TestCase):
    def test_extract_from_multiscene_synthetic_mp4_and_compile_work(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            media_dir = root / 'readonly_media'
            media_dir.mkdir()
            data_dir = root / 'sadeq_data'
            src_mp4 = _make_synthetic_multiscene_mp4(media_dir / 'ref_moody_cuts.mp4', bright=False)
            src_hash_before = _sha256_file(src_mp4)
            media_files_before = sorted(p.name for p in media_dir.iterdir())

            pack = se.extract_style_from_video(
                video_path=src_mp4,
                name='Moody Reel Reference',
                data_dir=data_dir,
                max_sample_frames=8,
                respect_brand_memory=True,
            )

            # 1. Source media strictly read-only (untouched & zero files written beside it)
            self.assertEqual(_sha256_file(src_mp4), src_hash_before)
            self.assertEqual(sorted(p.name for p in media_dir.iterdir()), media_files_before)

            # 2. Cut rhythm & cadence detected from real 3-scene FFmpeg scdet=t=12
            pack_id = pack['id']
            self.assertEqual(pack_id, 'custom-moody-reel-reference')
            self.assertEqual(pack['origin'], 'extracted_reference')
            metrics = pack['extracted_metrics']
            self.assertGreaterEqual(metrics['cuts_count'], 2)
            self.assertGreater(metrics['cuts_per_10s'], 2.0)
            self.assertGreater(metrics['median_shot_sec'], 0.8)
            self.assertLess(metrics['median_shot_sec'], 2.2)
            self.assertEqual(metrics['pacing_profile'], 'high_energy')

            # 3. Color, contrast, vivid accent & mood extracted accurately
            self.assertEqual(metrics['mood'], 'dark_luxury')
            self.assertTrue(metrics['accent_vivid'])
            self.assertRegex(metrics['accent_hex'], r'^#[0-9A-F]{6}$')
            self.assertRegex(metrics['p5_hex'], r'^#[0-9A-F]{6}$')
            self.assertRegex(metrics['p95_hex'], r'^#[0-9A-F]{6}$')
            self.assertRegex(metrics['dominant_surface_hex'], r'^#[0-9A-F]{6}$')
            # Accent must not be near-gray (channel spread > 40)
            ar, ag, ab = metrics['accent_rgb']
            self.assertGreater(max(ar, ag, ab) - min(ar, ag, ab), 40)
            # In-shot moving boxes must register non-zero motion energy
            self.assertGreater(metrics['motion_energy'], 0.0)
            self.assertGreaterEqual(metrics['motion_pairs_measured'], 1)
            self.assertIn(metrics['motion_profile'], ('subtle_drift', 'punch_in', 'kinetic_snappy'))

            # 4. Visual contact_sheet.png generated strictly inside <data_dir>/.render-cache/style-extract/<slug>/
            sheet_path = Path(pack['contact_sheet_path'])
            self.assertTrue(sheet_path.is_file())
            self.assertTrue(str(sheet_path.resolve()).startswith(str((data_dir / '.render-cache' / 'style-extract').resolve())))
            with Image.open(sheet_path) as sheet_img:
                self.assertEqual(sheet_img.format, 'PNG')
                self.assertGreaterEqual(sheet_img.width, 400)
                self.assertGreaterEqual(sheet_img.height, 300)

            # 5. Saved custom JSON strictly inside <data_dir>/style-packs/ & discoverable via list_style_packs
            saved_json = data_dir / 'style-packs' / f'{pack_id}.json'
            self.assertTrue(saved_json.is_file())
            persisted = json.loads(saved_json.read_text(encoding='utf-8'))
            self.assertEqual(persisted['id'], pack_id)
            self.assertEqual(persisted['origin'], 'extracted_reference')

            listed = sp.list_style_packs(data_dir=data_dir)
            self.assertIn(pack_id, [p['id'] for p in listed])

            # 6. Project memory brand color precedence (client brand colors stay protected!)
            no_brand = sp.get_style_pack(pack_id, data_dir=data_dir)
            self.assertEqual(no_brand['palette']['accent_source'], 'extracted_reference')
            self.assertEqual(no_brand['palette']['primary_accent'], metrics['accent_hex'])

            client_memory = {'profile': {'colors': ['#121820', '#2BB673']}}
            with_brand = sp.get_style_pack(pack_id, project_memory=client_memory, data_dir=data_dir)
            self.assertEqual(with_brand['palette']['accent_source'], 'project_memory')
            self.assertEqual(with_brand['palette']['primary_accent'], '#2BB673')

            # 7. style_compiler.compile_edit_spec() + patch_beat() compile cleanly with extracted custom pack!
            spec = {
                'schema_version': 'sadeq.edit_spec.v1',
                'style_pack': pack_id,
                'aspect': '9:16',
                'clips': [{'id': 'c1', 'asset': 'a1', 'start': 0.0, 'end': 4.5}],
                'captions': {'enabled': True, 'source': 'aligned_transcript', 'emphasis_words': ['الذكي']},
                'beats': [
                    {'id': 'b1', 'macro': 'depth_hook_title', 'at': 0.1, 'duration': 2.0, 'headline': 'قصة سريعة'},
                    {'id': 'b2', 'macro': 'glass_stat_card', 'at': 2.4, 'duration': 1.8, 'value': '3x', 'label': 'تفاعل أعلى'},
                ],
            }
            compiled = sc.compile_edit_spec(
                spec,
                project_memory=client_memory,
                aligned_transcripts=_sample_transcript(),
                data_dir=data_dir,
            )
            self.assertEqual(compiled['style_pack'], pack_id)
            self.assertEqual(compiled['profile_colors'], ['#121820', '#2BB673'])
            self.assertGreaterEqual(compiled['caption_track']['y'], 56.0)
            self.assertLessEqual(compiled['caption_track']['y'], 70.0)
            self.assertTrue(len(compiled['caption_track']['phrases']) >= 1)
            self.assertEqual(len(compiled['layers']), 2)

            patched = sc.patch_beat(compiled, 'b2', {'value': '4x'}, data_dir=data_dir)
            stat = next(l for l in patched['layers'] if l.get('sourceMacroId') == 'b2')
            self.assertEqual(stat['value'], '4x')

    def test_bright_editorial_extraction_and_override_brand_memory_flag(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src_mp4 = _make_synthetic_multiscene_mp4(root / 'ref_bright.mp4', bright=True)
            data_dir = root / 'data'

            pack = se.extract_style_from_video(
                video_path=src_mp4,
                name='تحريري مشرق',
                data_dir=data_dir,
                max_sample_frames=6,
                respect_brand_memory=False,
            )
            metrics = pack['extracted_metrics']
            self.assertTrue(pack['id'].startswith('custom-'))
            self.assertGreaterEqual(metrics['cuts_count'], 1)
            self.assertEqual(metrics['mood'], 'bright_editorial')
            self.assertEqual(metrics['pacing_profile'], 'editorial')

            # When respect_brand_memory=False, extracted palette stays active even with project_memory
            client_memory = {'profile': {'colors': ['#000000', '#00FF00']}}
            loaded = sp.get_style_pack(pack['id'], project_memory=client_memory, data_dir=data_dir)
            self.assertEqual(loaded['palette']['accent_source'], 'extracted_reference')
            self.assertEqual(loaded['palette']['primary_accent'], metrics['accent_hex'])

    def test_download_public_reference_safety_and_error_guards(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp) / 'data'
            # Rejects non-HTTP schemes, embedded creds, and auth/cookie bypass flags
            with self.assertRaises(ValueError):
                se.download_public_reference('file:///etc/passwd', data_dir)
            with self.assertRaises(ValueError):
                se.download_public_reference('https://user:secret@example.com/v.mp4', data_dir)
            with self.assertRaises(ValueError):
                se.download_public_reference('--cookies=bad.txt', data_dir)
            with self.assertRaises(ValueError):
                se.download_public_reference('https://example.com/public', data_dir, extra_args=['--cookies-from-browser', 'chrome'])

            # Clear error when yt-dlp is not installed on PATH
            with mock.patch('shutil.which', return_value=None):
                with self.assertRaises(RuntimeError) as ctx:
                    se.download_public_reference('https://example.com/public', data_dir)
                self.assertIn('yt-dlp', str(ctx.exception))

            # Clear error when URL is gated / requires login or CAPTCHA
            fake_proc = subprocess.CompletedProcess(
                args=['yt-dlp'],
                returncode=1,
                stdout='',
                stderr='ERROR: Sign in to confirm you are not a bot. Use --cookies-from-browser',
            )
            with mock.patch('shutil.which', return_value='/usr/local/bin/yt-dlp'), \
                 mock.patch('subprocess.run', return_value=fake_proc) as run_mock:
                with self.assertRaises(RuntimeError) as ctx:
                    se.download_public_reference('https://example.com/private', data_dir)
                self.assertIn('public reference videos', str(ctx.exception))
                called_cmd = run_mock.call_args[0][0]
                self.assertIn('--no-cookies', called_cmd)
                self.assertIn('--no-cookies-from-browser', called_cmd)


if __name__ == '__main__':
    unittest.main()
