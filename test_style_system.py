"""Comprehensive unit tests for Sadeq Studio's Dynamic Font Registry,
Timeline Schema v2, 12 Original Style Packs, and Tier-3 AI Style Compiler.
"""
from __future__ import annotations

import copy
import json
import tempfile
import time
import unittest
from pathlib import Path

import style_compiler as sc
import style_packs as sp
import timeline_v2 as tv2
import typography as typo


def _sample_arabic_transcript() -> dict:
    """Realistic Iraqi Arabic + English word-aligned transcript with prosody & silences."""
    words = [
        # Clause 1: "أكبر غلطة يسووها أصحاب المشاريع في الإعلانات"
        {'text': 'أكبر', 'start': 0.20, 'end': 0.50, 'emphasis': 0.45, 'confidence': 0.96},
        {'text': 'غلطة', 'start': 0.52, 'end': 0.92, 'emphasis': 0.92, 'confidence': 0.98},
        {'text': 'يسووها', 'start': 0.95, 'end': 1.35, 'emphasis': 0.40, 'confidence': 0.93},
        {'text': 'أصحاب', 'start': 1.38, 'end': 1.72, 'emphasis': 0.35, 'confidence': 0.95},
        {'text': 'المشاريع', 'start': 1.75, 'end': 2.25, 'emphasis': 0.55, 'confidence': 0.97},
        {'text': 'في', 'start': 2.28, 'end': 2.42, 'emphasis': 0.20, 'confidence': 0.99},
        {'text': 'الإعلانات', 'start': 2.44, 'end': 3.00, 'emphasis': 0.72, 'confidence': 0.96},
        # Natural 160ms micro-breath (MUST be preserved by tighten_silences)
        {'text': 'إنهم', 'start': 3.16, 'end': 3.45, 'emphasis': 0.30, 'confidence': 0.94},
        {'text': 'يصرفون', 'start': 3.48, 'end': 3.92, 'emphasis': 0.50, 'confidence': 0.95},
        {'text': '80%', 'start': 3.95, 'end': 4.45, 'emphasis': 0.88, 'confidence': 0.99},
        {'text': 'من', 'start': 4.48, 'end': 4.62, 'emphasis': 0.15, 'confidence': 0.99},
        {'text': 'الميزانية', 'start': 4.65, 'end': 5.20, 'emphasis': 0.62, 'confidence': 0.97},
        {'text': 'على', 'start': 5.22, 'end': 5.38, 'emphasis': 0.18, 'confidence': 0.98},
        {'text': 'فيديو', 'start': 5.40, 'end': 5.80, 'emphasis': 0.50, 'confidence': 0.97},
        {'text': 'واحد.', 'start': 5.82, 'end': 6.30, 'emphasis': 0.75, 'confidence': 0.96},
        # Dead-air silence of 1.30 seconds (6.30 -> 7.60): MUST be clamped to 180-240ms when tightened!
        {'text': 'بينما', 'start': 7.60, 'end': 7.95, 'emphasis': 0.35, 'confidence': 0.95},
        {'text': 'خوارزمية', 'start': 7.98, 'end': 8.55, 'emphasis': 0.58, 'confidence': 0.94},
        {'text': 'Meta', 'start': 8.58, 'end': 8.95, 'emphasis': 0.60, 'confidence': 0.98},
        {'text': 'تريد', 'start': 8.98, 'end': 9.28, 'emphasis': 0.30, 'confidence': 0.96},
        {'text': 'تنوع', 'start': 9.30, 'end': 9.80, 'emphasis': 0.91, 'confidence': 0.97},
        {'text': 'بصري', 'start': 9.83, 'end': 10.25, 'emphasis': 0.55, 'confidence': 0.95},
        {'text': 'حقيقي', 'start': 10.28, 'end': 10.85, 'emphasis': 0.78, 'confidence': 0.96},
    ]
    return {'a_roll_01': {'status': 'transcribed', 'words': words}}


class TypographyRegistryTests(unittest.TestCase):
    def test_backward_compatible_constants_and_settings(self):
        self.assertIn('Hacen Beirut', typo.FONTS)
        self.assertIn('Alexandria', typo.FONTS)
        self.assertIsInstance(typo.FONT_DIR, Path)
        self.assertEqual(typo.settings(), {'font': 'Hacen Beirut', 'style': 'classic'})
        self.assertEqual(
            typo.settings({'font': 'Alexandria', 'style': 'academy'}),
            {'font': 'Alexandria', 'style': 'academy'},
        )
        self.assertEqual(typo.font({'typography': {'font': 'Hacen Beirut', 'style': 'classic'}}), typo.FONTS['Hacen Beirut'])
        with self.assertRaises(ValueError):
            typo.settings({'font': 'Hacen Beirut', 'style': 'invalid_style'})
        with self.assertRaises(ValueError):
            typo.settings({'font': 'TotallyNonexistentFontXYZ', 'style': 'classic'})

    def test_discover_local_fonts_variable_and_static_weights_and_caching(self):
        typo.clear_font_cache()
        catalog = typo.discover_fonts()
        self.assertGreater(len(catalog), 10)

        # Caching check: second call should be near-instant (<2ms)
        t0 = time.perf_counter()
        catalog_cached = typo.discover_fonts()
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        self.assertIs(catalog, catalog_cached)
        self.assertLess(elapsed_ms, 2.0)

        # Verify Sadeq's locally installed Arabic + English fonts
        for expected in (
            'Alexandria', 'Noto Sans Arabic', 'Noto Kufi Arabic', 'Cairo',
            'Almarai', 'Hacen Beirut', 'Kufam', 'Rakkas', 'DIN Next LT Arabic',
            '29LT Bukra', 'Montserrat', 'Poppins', 'Gilda Display',
        ):
            self.assertIn(expected, catalog, f'Expected local font {expected!r} to be discovered')

        # Variable vs static detection
        self.assertTrue(catalog['Alexandria']['variable'])
        self.assertTrue(catalog['Noto Sans Arabic']['variable'])
        self.assertTrue(catalog['Montserrat']['variable'])
        self.assertFalse(catalog['Noto Kufi Arabic']['variable'])
        self.assertFalse(catalog['Cairo']['variable'])
        self.assertFalse(catalog['Almarai']['variable'])

        # Static multi-weight resolution
        kufi_black = typo.resolve_font('Noto Kufi Arabic', weight='Black')
        self.assertEqual(kufi_black['weight'], 900)
        self.assertTrue(kufi_black['path'].is_file())
        kufi_light = typo.resolve_font('Noto Kufi Arabic', weight=300)
        self.assertEqual(kufi_light['weight'], 300)
        self.assertNotEqual(kufi_black['path'], kufi_light['path'])

        cairo_light = typo.resolve_font('Cairo', weight='Light')
        cairo_black = typo.resolve_font('Cairo', weight=900)
        self.assertEqual(cairo_light['weight'], 300)
        self.assertEqual(cairo_black['weight'], 900)

    def test_resolve_fallbacks_extra_dirs_and_css_font_faces(self):
        # Fallback chain when primary font is absent
        res = typo.resolve_font('IBM Plex Sans Arabic', weight=700, fallbacks=['Alexandria', 'Hacen Beirut'])
        self.assertEqual(res['family'], 'Alexandria')
        self.assertTrue(res['fallback_used'])
        self.assertTrue(res['variable'])
        self.assertEqual(res['weight'], 700)

        # Synthetic extra_dirs filename heuristic (variable + static)
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            (p / 'SadeqCustom-VariableFont_wght.ttf').write_bytes(b'dummy')
            (p / 'SadeqStatic-Light.ttf').write_bytes(b'dummy')
            (p / 'SadeqStatic-ExtraBold.ttf').write_bytes(b'dummy')
            var_res = typo.resolve_font('SadeqCustom', weight=800, extra_dirs=[p])
            self.assertTrue(var_res['variable'])
            self.assertEqual(var_res['weight_range'], (100, 900))
            st_res = typo.resolve_font('SadeqStatic', weight='ExtraBold', extra_dirs=[p])
            self.assertFalse(st_res['variable'])
            self.assertEqual(st_res['weight'], 800)

        # CSS @font-face output (file:// and HTTP prefix)
        css_file = typo.css_font_faces(['Alexandria', 'Cairo'])
        self.assertIn("font-family: 'Alexandria';", css_file)
        self.assertIn('font-weight: 100 900;', css_file)
        self.assertIn('file://', css_file)
        self.assertIn("font-family: 'Cairo';", css_file)
        self.assertIn('font-weight: 300;', css_file)
        self.assertIn('font-weight: 900;', css_file)

        css_http = typo.css_font_faces(['Alexandria'], url_prefix='http://127.0.0.1:8794/fonts')
        self.assertIn("url('http://127.0.0.1:8794/fonts/Alexandria-VariableFont_wght.ttf')", css_http)


class TimelineV2SchemaTests(unittest.TestCase):
    def test_wrap_bidi_rtl_hygiene_and_idempotency(self):
        # Pure Arabic untouched
        pure_ar = 'أكبر غلطة يسووها أصحاب المشاريع بالإعلانات'
        self.assertEqual(tv2.wrap_bidi_rtl(pure_ar), pure_ar)

        # Ratios, percentages, Latin acronyms, prices, signed changes, multi-word Latin
        self.assertEqual(
            tv2.wrap_bidi_rtl('نسبة 9/10 من الإعلانات تصرف 80% بدون AI بسعر $120'),
            'نسبة <bdi dir="ltr">9/10</bdi> من الإعلانات تصرف <bdi dir="ltr">80%</bdi> بدون <bdi dir="ltr">AI</bdi> بسعر <bdi dir="ltr">$120</bdi>',
        )
        self.assertEqual(
            tv2.wrap_bidi_rtl('نمو +24% مع Meta Ads و GPT-5.4 بسعر 25,000 د.ع'),
            'نمو <bdi dir="ltr">+24%</bdi> مع <bdi dir="ltr">Meta Ads</bdi> و <bdi dir="ltr">GPT-5.4</bdi> بسعر <bdi dir="ltr">25,000</bdi> د.ع',
        )

        # Digit+Latin unit suffixes (2s, 4K, 60fps, 1080p) stay single LTR <bdi> runs (never flip to s2)
        self.assertEqual(
            tv2.wrap_bidi_rtl('نفس الزاوية ونفس الهوك 2s بدقة 4K وسرعة 60fps و 1080p'),
            'نفس الزاوية ونفس الهوك <bdi dir="ltr">2s</bdi> بدقة <bdi dir="ltr">4K</bdi> وسرعة <bdi dir="ltr">60fps</bdi> و <bdi dir="ltr">1080p</bdi>',
        )

        # Strict idempotency
        once = tv2.wrap_bidi_rtl('ربح 13% → 0% خلال 10 أيام على iOS 26')
        self.assertEqual(tv2.wrap_bidi_rtl(once), once)
        self.assertNotIn('<bdi dir="ltr"><bdi', once)

    def test_legacy_v1_backward_compat_and_pinpointed_errors(self):
        v1_work = {
            'ratio': '9:16',
            'renderer': 'remotion',
            'timeline': [{'id': 'a1b2c3d4', 'asset': 'vid1', 'start': 0.0, 'end': 4.0, 'text': 'مرحبا'}],
            'layers': [{'id': 'aabbccdd', 'type': 'text', 'text': 'صادق ستوديو', 'start': 0.5, 'end': 3.5, 'font': 'Hacen Beirut'}],
            'work_id': 'abcdef123456',
            'memory_revision': 3,
            'base_fingerprint': 'fp_base_01',
            'asset_fingerprints': {'vid1': 'fp_vid1'},
        }
        norm = tv2.validate_work_v2(v1_work)
        self.assertEqual(norm['schema_version'], tv2.SCHEMA_VERSION)
        self.assertEqual(norm['work_id'], 'abcdef123456')
        self.assertEqual(norm['memory_revision'], 3)
        self.assertEqual(norm['base_fingerprint'], 'fp_base_01')
        self.assertEqual(norm['asset_fingerprints'], {'vid1': 'fp_vid1'})

        # Pinpointed ValidationError carrying {field, item_id, index, message}
        bad_work = copy.deepcopy(v1_work)
        bad_work['timeline'][0]['speed'] = 9.5
        bad_work['layers'].append({'id': 'badstat01', 'type': 'glassStat', 'start': 0.0, 'end': 2.0})  # missing value
        with self.assertRaises(tv2.ValidationError) as ctx:
            tv2.validate_work_v2(bad_work)
        err = ctx.exception
        self.assertIsInstance(err, ValueError)
        self.assertEqual(len(err.errors), 2)
        fields = {e['field'] for e in err.errors}
        item_ids = {e['item_id'] for e in err.errors}
        self.assertIn('timeline.speed', fields)
        self.assertIn('layers.value', fields)
        self.assertIn('a1b2c3d4', item_ids)
        self.assertIn('badstat01', item_ids)

    def test_decoupled_caption_track_safe_zone_and_all_structured_cards(self):
        # 150 phrases (>100 visual layer cap!) must validate cleanly in caption_track
        many_phrases = [
            {
                'id': f'cap_{i:04d}',
                'start': round(i * 0.8, 2),
                'end': round(i * 0.8 + 0.7, 2),
                'text': f'جملة {i}',
                'words': [
                    {'text': 'جملة', 'start': round(i * 0.8, 2), 'end': round(i * 0.8 + 0.35, 2), 'emphasis': False, 'accent': False},
                    {'text': str(i), 'start': round(i * 0.8 + 0.36, 2), 'end': round(i * 0.8 + 0.7, 2), 'emphasis': True, 'accent': True},
                ],
            }
            for i in range(150)
        ]
        norm_cap, cap_warnings = tv2.validate_caption_track({'enabled': True, 'theme': 'one_loud_word', 'y': 82.0, 'phrases': many_phrases})
        self.assertEqual(len(norm_cap['phrases']), 150)
        # y=82% (Reels bottom chrome) must clamp to 70.0 and warn
        self.assertEqual(norm_cap['y'], 70.0)
        self.assertTrue(any(w['field'] == 'caption_track.y' for w in cap_warnings))

        # Validate ALL 9 original structured card types + v2 clips + audio + film_finish + re-validation idempotency
        full_work = {
            'ratio': '9:16',
            'renderer': 'hybrid',
            'timeline': [{
                'id': 'c01',
                'asset': 'a1',
                'start': 0.0,
                'end': 10.0,
                'camera': {'mode': 'punchIn', 'scale': 1.12, 'anchorX': 50, 'anchorY': 36},
                'transitionOut': {'type': 'lightLeak', 'duration': 0.3, 'sfx': 'whoosh_soft'},
                'speed': 1.0,
                'color': {'preset': 'warm_editorial', 'grain': 0.15, 'matchWhiteBalance': True},
                'audioGain': -1.0,
                'audioLeadMs': 200,
                'audioLagMs': 150,
            }],
            'v2_clips': [{
                'id': 'v2_01',
                'asset': 'b1',
                'start': 0.0,
                'end': 3.0,
                'at': 2.0,
                'duration': 3.0,
                'mode': 'pip',
                'pipRect': {'x': 44, 'y': 24, 'width': 44, 'height': 32, 'borderRadius': 24},
                'jCutMs': 200,
                'mute': True,
            }],
            'caption_track': norm_cap,
            'layers': [
                {'id': 'l0000001', 'type': 'calloutFrame', 'start': 0.2, 'end': 2.5, 'title': 'التنوع البصري', 'bullets': ['هوك واضح'], 'frameStyle': 'corner_ticks', 'sourceMacroId': 'b1'},
                {'id': 'l0000002', 'type': 'glassStat', 'start': 2.6, 'end': 5.0, 'value': '80%', 'label': 'ميزانية الإعلانات', 'glass': True, 'spring': 'snappy_card', 'directionalBlur': True},
                {'id': 'l0000003', 'type': 'rtlChecklist', 'start': 5.1, 'end': 8.0, 'title': 'الخطوات', 'items': [{'text': 'تصوير طبيعي', 'checked': True}]},
                {'id': 'l0000004', 'type': 'lowerThird', 'start': 0.5, 'end': 3.5, 'speakerName': 'صادق عمار', 'role': 'مؤسس Sadeq Studio', 'badge': 'accent_bar'},
                {'id': 'l0000005', 'type': 'stackTag', 'start': 3.5, 'end': 6.0, 'items': ['كل عميل يحتاجك', 'كل قرار يرجعلك']},
                {'id': 'l0000006', 'type': 'progressBar', 'start': 6.0, 'end': 8.5, 'label': 'نسبة الإنجاز', 'fromValue': 20, 'toValue': 95},
                {'id': 'l0000007', 'type': 'depthTitle', 'start': 0.1, 'end': 2.0, 'text': '9/10 إعلانات', 'kicker': 'تنويع', 'headGap': True, 'headBox': {'detected': True, 'cx': 0.5, 'cy': 0.32, 'width': 0.24, 'height': 0.26}},
                {'id': 'l0000008', 'type': 'glassArch', 'start': 2.0, 'end': 4.5, 'headline': 'فخامة', 'edgeGlow': True},
                {'id': 'l0000009', 'type': 'paperQuote', 'start': 7.0, 'end': 9.5, 'text': 'القصة القوية تبدأ بلقطة حقيقية', 'shadow': 'physical_paper', 'locked': True},
                {'id': 'l0000010', 'type': 'hairlineFrame', 'start': 0.5, 'end': 3.0, 'kicker': 'تحريري', 'headline': 'بساطة مقصودة', 'subtitle': '1px خط شعرة', 'cornerTicks': True, 'lineWidth': 1.0},
                {'id': 'l0000011', 'type': 'deviceMockup', 'start': 3.2, 'end': 6.0, 'device': 'phone', 'title': 'تطبيق المتجر', 'value': '+42%', 'label': 'نمو الطلبات', 'rotateY': -14.0, 'rotateX': 6.0, 'sheen': True},
            ],
            'audio_tracks': {
                'music': {'enabled': True, 'path': '/tmp/bed.wav', 'volumeDb': -15, 'duckDb': -16, 'fadeIn': 0.5, 'fadeOut': 1.0},
                'sfx': [{'id': 'sfx001', 'preset': 'tick_muted', 'at': 2.6, 'volumeDb': -20, 'pitchJitter': 0.04}],
                'autoVelocitySfx': True,
            },
            'autoVelocitySfx': True,
            'film_finish': {'grainOpacity': 0.16, 'halationOpacity': 0.18, 'vignetteStrength': 0.22, 'matchWhiteBalance': True},
        }
        v_once = tv2.validate_work_v2(full_work)
        # Depth defaults & new structured types verified
        by_type = {l['type']: l for l in v_once['layers']}
        self.assertEqual(by_type['depthTitle']['zPlane'], 'behind_subject')
        self.assertTrue(by_type['depthTitle']['headGap'])
        self.assertEqual(by_type['depthTitle']['headBox']['cx'], 0.5)
        self.assertEqual(by_type['glassArch']['zPlane'], 'behind_subject')
        self.assertIn('<bdi dir="ltr">9/10</bdi>', by_type['depthTitle']['bidiText'])
        self.assertIn('<bdi dir="ltr">80%</bdi>', by_type['glassStat']['bidiValue'])
        self.assertIn('<bdi dir="ltr">1px</bdi>', by_type['hairlineFrame']['bidiSubtitle'])
        self.assertEqual(by_type['deviceMockup']['device'], 'phone')
        self.assertIn('<bdi dir="ltr">+42%</bdi>', by_type['deviceMockup']['bidiValue'])
        self.assertTrue(v_once['audio_tracks']['autoVelocitySfx'])
        self.assertTrue(v_once['autoVelocitySfx'])
        # Idempotent re-validation MUST succeed
        v_twice = tv2.validate_work_v2(v_once)
        self.assertEqual(len(v_twice['layers']), 11)


class StylePacksTests(unittest.TestCase):
    def test_all_twelve_original_packs_invariants_and_local_fonts(self):
        listing = sp.list_style_packs()
        self.assertEqual(len(listing), 12)
        self.assertEqual(len(sp.BUILTIN_STYLE_PACKS), 12)
        self.assertEqual(
            [p['id'] for p in listing],
            [
                'studio-wall-depth',
                'editorial-spotlight',
                'podcast-rhythm',
                'glass-clarity',
                'lounge-prestige',
                'tactile-story',
                'hairline-editorial',
                'documentary-depth',
                'device-showcase',
                'realestate-speedramp',
                'walktalk-gold-depth',
                'luxury-serif-authority',
            ],
        )

        forbidden_terms = (
            'figma', 'apple maps', 'ios toggle', 'win95', 'editaclub', 'ali abdaal',
            'pinterest', 'dhilal', 'zest', 'huspy', 'damac', 'serhant',
        )
        for row in listing:
            raw_def_blob = json.dumps(sp.BUILTIN_STYLE_PACKS[row['id']], ensure_ascii=False).casefold()
            self.assertNotIn('/users/', raw_def_blob, f'Static pack definition {row["id"]} must not hardcode personal paths')
            self.assertNotIn('http://', raw_def_blob)
            self.assertNotIn('https://', raw_def_blob)
            pack = sp.get_style_pack(row['id'])
            self.assertFalse(pack['custom'])
            self.assertEqual(pack['origin'], 'builtin')
            self.assertTrue(pack['respect_brand_memory'])
            # Chest safe zone & right-button clearance
            self.assertGreaterEqual(pack['captions']['safe_y_pct'], 56.0)
            self.assertLessEqual(pack['captions']['safe_y_pct'], 70.0)
            self.assertEqual(pack['captions']['safe_x_max_pct'], 85.0)
            self.assertLessEqual(pack['captions']['x_pct'] + pack['captions']['max_width_pct'] / 2.0, 85.0)
            # Arabic craft guardrails
            self.assertAlmostEqual(pack['typography']['arabic_optical_scale'], 1.10)
            self.assertAlmostEqual(pack['typography']['line_height'], 1.42)
            self.assertTrue(pack['typography']['whole_word_only'])
            self.assertTrue(pack['typography']['isolation'])
            # Pacing & audio guardrails
            clamp_min, clamp_max = pack['pacing_guardrails']['silence_clamp_ms']
            self.assertGreaterEqual(clamp_min, 180)
            self.assertLessEqual(clamp_max, 240)
            self.assertGreaterEqual(pack['audio_mix']['sfx_headroom_db'], -24.0)
            self.assertLessEqual(pack['audio_mix']['sfx_headroom_db'], -18.0)
            # Real local fonts resolved
            self.assertTrue(Path(pack['resolved_fonts']['display']['path']).is_file())
            self.assertTrue(Path(pack['resolved_fonts']['caption']['path']).is_file())
            self.assertTrue(Path(pack['resolved_fonts']['latin']['path']).is_file())
            # Zero trademarked/copied motifs or private names anywhere in pack payload
            blob = json.dumps(pack, ensure_ascii=False).casefold()
            for term in forbidden_terms:
                self.assertNotIn(term, blob, f'Pack {row["id"]} must not contain {term!r}')

    def test_promoted_craft_packs_compile_brand_precedence_and_alias_fallback(self):
        speedramp = sp.get_style_pack('realestate-speedramp')
        walktalk = sp.get_style_pack('walktalk-gold-depth')
        serif_auth = sp.get_style_pack('luxury-serif-authority')

        # Sub-Style A / B1 / B2 signature invariants
        self.assertEqual(speedramp['name_ar'], 'تور عقاري سبيد-رامب')
        self.assertEqual(speedramp['motion']['target_fps'], 24)
        self.assertEqual(speedramp['pacing_guardrails']['target_asl_sec'], [1.5, 1.8])
        self.assertAlmostEqual(speedramp['pacing_guardrails']['climax_asl_sec'], 0.45)
        self.assertEqual(speedramp['motion']['default_transition']['type'], 'whipLeft')
        self.assertEqual(speedramp['audio_mix']['target_lufs'], -14.0)
        for sfx_name in ('whoosh_soft', 'thump_soft', 'riser_soft'):
            self.assertIn(sfx_name, speedramp['audio_mix']['preferred_sfx'])
        self.assertEqual(speedramp['palette']['accent_source'], 'pack_default')

        self.assertEqual(walktalk['name_ar'], 'مشي وحوار عمق ذهبي')
        self.assertEqual(walktalk['pacing_guardrails']['target_asl_sec'], [2.5, 3.2])
        self.assertEqual(walktalk['palette']['primary_accent'], '#F5E6B8')
        self.assertEqual(walktalk['palette']['accent_source'], 'pack_default')
        self.assertEqual(walktalk['captions']['theme'], 'chest_whisper')
        self.assertAlmostEqual(walktalk['captions']['safe_y_pct'], 63.0)
        self.assertTrue(walktalk['surface']['head_gap_kashida'])
        self.assertEqual(walktalk['motion']['default_transition']['type'], 'lightLeak')
        self.assertEqual(walktalk['motion']['secondary_transition']['type'], 'whipLeft')

        self.assertEqual(serif_auth['name_ar'], 'سلطة تحريرية فاخرة')
        self.assertEqual(serif_auth['pacing_guardrails']['target_asl_sec'], [2.8, 3.5])
        self.assertEqual(serif_auth['typography']['display_font'], 'Kufam')
        self.assertEqual(serif_auth['typography']['caption_font'], 'Cairo')
        self.assertEqual(serif_auth['typography']['latin_font'], 'Gilda Display')
        self.assertEqual(serif_auth['captions']['theme'], 'chest_whisper')
        self.assertEqual(serif_auth['motion']['default_transition']['type'], 'rackFocus')
        self.assertTrue(serif_auth['surface']['head_gap_kashida'])

        # Strict project-memory brand precedence over promoted pack defaults
        client_brand = {'profile': {'colors': ['#101820', '#2BB673']}}
        for pid in ('realestate-speedramp', 'walktalk-gold-depth', 'luxury-serif-authority'):
            branded = sp.get_style_pack(pid, project_memory=client_brand)
            self.assertEqual(branded['palette']['accent_source'], 'project_memory')
            self.assertEqual(branded['palette']['primary_accent'], '#2BB673')
            self.assertEqual(branded['captions']['emphasisColor'], '#2BB673')

        # Graceful legacy alias fallback when no custom override exists in data_dir
        with tempfile.TemporaryDirectory() as tmp:
            empty_data = Path(tmp) / 'empty_data'
            for legacy_id, canonical_id in sp.LEGACY_STYLE_PACK_ALIASES.items():
                self.assertTrue(sp.has_style_pack(legacy_id))
                self.assertTrue(sp.has_style_pack(legacy_id, data_dir=empty_data))
                resolved = sp.get_style_pack(legacy_id, data_dir=empty_data)
                self.assertEqual(resolved['id'], canonical_id)
                self.assertFalse(resolved['custom'])
                self.assertEqual(resolved['origin'], 'builtin')

            # Custom override on disk still takes precedence over alias fallback when present
            override_raw = copy.deepcopy(sp.get_style_pack('walktalk-gold-depth'))
            override_raw['id'] = 'custom-walktalk-gold-depth'
            override_raw['name_en'] = 'Local Override Walk-and-Talk'
            sp.save_custom_style_pack(empty_data, override_raw)
            overridden = sp.get_style_pack('custom-walktalk-gold-depth', data_dir=empty_data)
            self.assertTrue(overridden['custom'])
            self.assertEqual(overridden['id'], 'custom-walktalk-gold-depth')
            self.assertEqual(overridden['name_en'], 'Local Override Walk-and-Talk')

        # Compile ALL 12 built-in packs + legacy alias cleanly through style_compiler.compile_edit_spec()
        transcripts = _sample_arabic_transcript()
        media_analysis = {
            'a_roll_01': {
                'face_box': {'cx': 50.0, 'cy': 30.0, 'w': 28.0, 'h': 26.0},
                'head_box': {'detected': True, 'cx': 0.50, 'cy': 0.30, 'width': 0.24, 'height': 0.24},
            },
        }
        for pid in (*sp.STYLE_PACK_IDS, 'custom-walktalk-gold-depth'):
            spec = {
                'schema_version': 'sadeq.edit_spec.v1',
                'style_pack': pid,
                'aspect': '9:16',
                'clips': [{'id': 'c1', 'asset': 'a_roll_01', 'start': 0.0, 'end': 6.0}],
                'captions': {'enabled': True, 'source': 'aligned_transcript', 'emphasis_words': ['غلطة', '80%']},
                'beats': [
                    {'id': 'b_hook', 'macro': 'depth_hook_title', 'at_clip': 'c1', 'offset': 0.1, 'duration': 2.2, 'headline': 'الفخامة'},
                    {'id': 'b_stat', 'macro': 'glass_stat_card', 'at': 3.2, 'duration': 2.2, 'value': '15%', 'label': 'دفعة أولى'},
                ],
            }
            validation = sc.validate_edit_spec(spec)
            self.assertTrue(validation['ok'], f'validate_edit_spec failed for {pid}: {validation["errors"]}')
            compiled = sc.compile_edit_spec(
                spec,
                project_memory=client_brand,
                aligned_transcripts=transcripts,
                media_analysis=media_analysis,
            )
            expected_id = sp.LEGACY_STYLE_PACK_ALIASES.get(pid, pid)
            self.assertEqual(compiled['style_pack'], expected_id)
            self.assertEqual(compiled['profile_colors'], ['#101820', '#2BB673'])
            self.assertEqual(compiled['caption_track']['emphasisColor'], '#2BB673')
            self.assertGreaterEqual(compiled['caption_track']['y'], 56.0)
            self.assertLessEqual(compiled['caption_track']['y'], 70.0)
            self.assertGreaterEqual(len(compiled['caption_track']['phrases']), 3)
            if expected_id in ('realestate-speedramp', 'walktalk-gold-depth', 'luxury-serif-authority'):
                dh = next(l for l in compiled['layers'] if l['type'] == 'depthTitle')
                self.assertTrue(dh['headGap'])
                self.assertEqual(dh['zPlane'], 'behind_subject')

    def test_public_craft_playbook_cleanliness_and_coverage(self):
        playbook_path = Path(__file__).resolve().parent / 'skills' / 'sadeq-studio' / 'references' / 'craft-playbook.md'
        self.assertTrue(playbook_path.is_file(), 'Expected craft-playbook.md to ship inside skills/sadeq-studio/references/')
        content = playbook_path.read_text(encoding='utf-8')
        line_count = len(content.splitlines())
        self.assertGreaterEqual(line_count, 120)
        self.assertLessEqual(line_count, 230)

        # Required craft principles covered
        for required in (
            'realestate-speedramp',
            'walktalk-gold-depth',
            'luxury-serif-authority',
            '70 / 20 / 10',
            'headGap',
            '56..70%',
            '<bdi dir="ltr">',
            'tabular-nums',
            '180–240ms',
            '150–320ms',
            'respect_brand_memory',
        ):
            self.assertIn(required, content, f'craft-playbook.md missing required topic {required!r}')

        # Strict public-repo cleanliness: zero personal paths, URLs, handles, or private client/third-party names
        lowered = content.casefold()
        for forbidden in (
            '/users/',
            '/home/',
            'c:\\users',
            'http://',
            'https://',
            'pinterest',
            'dhilal',
            'zest',
            'huspy',
            'damac',
            'barari',
            'serhant',
            'ali abdaal',
            'editaclub',
            'figma',
            'apple maps',
            'win95',
        ):
            self.assertNotIn(forbidden, lowered, f'craft-playbook.md leaked forbidden token {forbidden!r}')

    def test_project_memory_brand_color_precedence_and_isolation(self):
        brand_green = {'profile': {'colors': ['#F4F6EE', '#2E7D32']}}
        brand_gold = {'render_style': {'colors': ['#12141A', '#D49A3A']}}
        brand_crimson = {'primary_accent': '#E63946', 'brand_primary': '#111111'}

        p_neutral = sp.get_style_pack('glass-clarity')
        p_green = sp.get_style_pack('glass-clarity', project_memory=brand_green)
        p_gold = sp.get_style_pack('glass-clarity', project_memory=brand_gold)
        p_crimson = sp.get_style_pack('glass-clarity', project_memory=brand_crimson)

        self.assertEqual(p_neutral['palette']['accent_source'], 'neutral_fallback')
        self.assertEqual(p_green['palette']['primary_accent'], '#2E7D32')
        self.assertEqual(p_gold['palette']['primary_accent'], '#D49A3A')
        self.assertEqual(p_crimson['palette']['primary_accent'], '#E63946')
        self.assertEqual(p_green['captions']['emphasisColor'], '#2E7D32')
        self.assertEqual(p_gold['captions']['emphasisColor'], '#D49A3A')
        # Zero cross-project mutation/bleed
        p_green['palette']['primary_accent'] = '#000000'
        self.assertEqual(sp.get_style_pack('glass-clarity', project_memory=brand_green)['palette']['primary_accent'], '#2E7D32')


class StyleCompilerTests(unittest.TestCase):
    def test_compile_all_macros_speed_arabic_chunking_and_silence_clamping(self):
        transcripts = _sample_arabic_transcript()
        media_analysis = {
            'a_roll_01': {'face_box': {'cx': 50.0, 'cy': 30.0, 'w': 30.0, 'h': 26.0}},
        }
        brand_memory = {'profile': {'colors': ['#101820', '#2BB673']}}

        spec = {
            'schema_version': 'sadeq.edit_spec.v1',
            'style_pack': 'glass-clarity',
            'aspect': '9:16',
            'work_id': 'work12345678',
            'memory_revision': 7,
            'base_fingerprint': 'fp_base_999',
            'asset_fingerprints': {'a_roll_01': 'sha_a1', 'b_roll_01': 'sha_b1'},
            'clips': [
                {'id': 'c1', 'asset': 'a_roll_01', 'start': 0.0, 'end': 11.0, 'role': 'a_roll', 'tighten_silences': True},
                {'id': 'b1', 'asset': 'b_roll_01', 'start': 0.0, 'end': 2.4, 'role': 'b_roll', 'overlay_on': 'c1', 'at_source_t': 4.8, 'j_cut_ms': 200, 'mute': True},
            ],
            'captions': {
                'enabled': True,
                'source': 'aligned_transcript',
                'emphasis_words': ['غلطة', '80%', 'تنوع'],
            },
            'beats': [
                {'id': 'b_hook', 'macro': 'depth_hook_title', 'at_clip': 'c1', 'offset': 0.1, 'duration': 2.2, 'kicker': 'إعلانات ميتا', 'headline': 'ليش إعلانك يوقف؟'},
                {'id': 'b_zoom', 'macro': 'camera_punch_in', 'at_clip': 'c1', 'anchor_word': 'غلطة', 'scale': 1.13, 'mode': 'smooth_push', 'hold': 2.4},
                {'id': 'b_stat', 'macro': 'glass_stat_card', 'at_clip': 'c1', 'anchor_word': '80%', 'duration': 2.4, 'value': '80%', 'label': 'ميزانية على فيديو واحد'},
                {'id': 'b_call', 'macro': 'editorial_callout', 'at': 6.6, 'duration': 2.4, 'title': 'التنوع البصري', 'bullets': ['هوك مختلف', 'إيقاع طبيعي']},
                {'id': 'b_chk', 'macro': 'rtl_checklist', 'at': 3.0, 'duration': 2.0, 'title': 'المطلوب', 'items': ['فكرة واضحة', 'صوت نظيف']},
                {'id': 'b_lt', 'macro': 'lower_third', 'at': 0.4, 'duration': 2.5, 'speaker_name': 'صادق عمار', 'role': 'خبير إعلانات'},
                {'id': 'b_tags', 'macro': 'stack_tags', 'at': 5.2, 'duration': 2.0, 'tags': ['كل عميل يحتاجك', 'كل قرار يرجعلك']},
                {'id': 'b_quote', 'macro': 'paper_quote', 'at': 7.5, 'duration': 2.0, 'quote': 'الإعلان الحقيقي يشبه الناس'},
                {'id': 'b_arch', 'macro': 'glass_arch', 'at': 0.0, 'duration': 2.0, 'headline': 'نظام'},
                {'id': 'b_pip', 'macro': 'pip_mode', 'at': 4.0, 'duration': 2.0, 'asset': 'b_roll_01'},
                {'id': 'b_mus', 'macro': 'music', 'asset': 'bed_01', 'volume_db': -15, 'duck_db': -17},
                {'id': 'b_vo', 'macro': 'voiceover', 'asset': 'vo_01', 'gain': 0.85},
            ],
        }

        # Warm font cache first, then benchmark compile speed (<50ms)
        typo.discover_fonts()
        t0 = time.perf_counter()
        compiled = sc.compile_edit_spec(
            spec,
            project_memory=brand_memory,
            aligned_transcripts=transcripts,
            media_analysis=media_analysis,
        )
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        self.assertLess(elapsed_ms, 50.0, f'Expected <50ms compile time, got {elapsed_ms:.2f}ms')
        self.assertLess(compiled['compile_ms'], 50.0)

        # Conflict tokens preserved verbatim
        self.assertEqual(compiled['work_id'], 'work12345678')
        self.assertEqual(compiled['memory_revision'], 7)
        self.assertEqual(compiled['base_fingerprint'], 'fp_base_999')
        self.assertEqual(compiled['asset_fingerprints'], {'a_roll_01': 'sha_a1', 'b_roll_01': 'sha_b1'})

        # Brand color applied (no bleed)
        self.assertEqual(compiled['profile_colors'], ['#101820', '#2BB673'])
        self.assertEqual(compiled['caption_track']['emphasisColor'], '#2BB673')

        # Silence tightening: 1.30s dead air (6.30 -> 7.60) split c1 into 2 sub-clips clamped to ~180-240ms
        # while 160ms micro-breath (3.00 -> 3.16) was NOT cut!
        self.assertEqual(len(compiled['timeline']), 2)
        gap_cut_out = compiled['timeline'][0]['end']
        gap_cut_in = compiled['timeline'][1]['start']
        remaining_silence_ms = ((gap_cut_out - 6.30) + (7.60 - gap_cut_in)) * 1000.0
        self.assertGreaterEqual(remaining_silence_ms, 175.0)
        self.assertLessEqual(remaining_silence_ms, 245.0)

        # Captions grounded strictly in transcript, 2-4 words, zero stranded Arabic prepositions, One Loud Word
        phrases = compiled['caption_track']['phrases']
        self.assertGreaterEqual(len(phrases), 5)
        self.assertGreaterEqual(compiled['caption_track']['y'], 56.0)
        self.assertLessEqual(compiled['caption_track']['y'], 70.0)
        all_words_out = [w['text'] for p in phrases for w in p['words']]
        all_words_in = [w['text'] for w in transcripts['a_roll_01']['words']]
        self.assertEqual(all_words_out, all_words_in)

        for p_idx, phrase in enumerate(phrases):
            self.assertLessEqual(len(phrase['words']), 4)
            # At most ONE emphasized word per phrase
            emph_count = sum(1 for w in phrase['words'] if w['emphasis'])
            self.assertLessEqual(emph_count, 1)
            # Never strand Arabic prepositions like في / على / من at the end of a non-final phrase
            if p_idx < len(phrases) - 1:
                last_w = phrase['words'][-1]['text']
                self.assertNotIn(last_w, {'في', 'على', 'من'}, f'Stranded preposition at end of phrase: {phrase["text"]!r}')

        # Verify BiDi wrapping on 80% & Meta
        bidi_joined = ' '.join(p['bidiText'] for p in phrases)
        self.assertIn('<bdi dir="ltr">80%</bdi>', bidi_joined)
        self.assertIn('<bdi dir="ltr">Meta</bdi>', bidi_joined)

        # Verify all macro-compiled objects carry sourceMacroId
        for lyr in compiled['layers']:
            self.assertIn('sourceMacroId', lyr)
        self.assertTrue(any(v['mode'] == 'cutaway' for v in compiled['v2_clips']))
        self.assertTrue(any(v['mode'] == 'pip' and v.get('sourceMacroId') == 'b_pip' for v in compiled['v2_clips']))
        self.assertEqual(compiled['audio_tracks']['music']['asset'], 'bed_01')
        self.assertEqual(compiled['audio_tracks']['voiceover']['asset'], 'vo_01')

        # Pacing warnings emitted because we intentionally packed multiple foreground cards closely
        warning_codes = {w['code'] for w in compiled['warnings']}
        self.assertIn('pacing_card_cooldown', warning_codes)

    def test_face_avoidance_and_locked_layer_preservation(self):
        # Face occupies center-upper area (y: 17..45, x: 35..65)
        media_high_face = {'a1': {'face_box': {'cx': 50.0, 'cy': 31.0, 'w': 30.0, 'h': 28.0}}}
        # Face occupies mid-lower area (y: 35..63, x: 35..65)
        media_low_face = {'a1': {'face_box': {'cx': 50.0, 'cy': 49.0, 'w': 30.0, 'h': 28.0}}}

        locked_manual = {
            'id': 'deadbeef1234',
            'type': 'text',
            'text': 'شعار يدوي مقفول',
            'start': 0.0,
            'end': 4.0,
            'x': 28.0,
            'y': 18.0,
            'width': 34.0,
            'font': 'Hacen Beirut',
            'fontSize': 48,
            'color': '#FFFFFF',
            'locked': True,
        }
        existing = {
            'work_id': 'keep_work_01',
            'memory_revision': 4,
            'base_fingerprint': 'keep_fp',
            'asset_fingerprints': {'a1': 'sha1'},
            'layers': [
                locked_manual,
                {'id': '11223344aabb', 'type': 'text', 'text': 'قديم غير مقفول', 'start': 0.0, 'end': 2.0, 'font': 'Hacen Beirut', 'locked': False},
            ],
        }
        spec = {
            'style_pack': 'editorial-spotlight',
            'aspect': '9:16',
            'clips': [{'id': 'c1', 'asset': 'a1', 'start': 0.0, 'end': 8.0}],
            'captions': {'enabled': True, 'source': 'aligned_transcript'},
            'beats': [
                {'id': 'stat1', 'macro': 'glass_stat_card', 'at': 1.0, 'duration': 2.5, 'value': '9/10', 'label': 'نسبة التفاعل'},
            ],
        }

        out_high = sc.compile_edit_spec(spec, media_analysis=media_high_face, existing_work=existing)
        out_low = sc.compile_edit_spec(spec, media_analysis=media_low_face, existing_work=existing)

        # Locked layer preserved verbatim; unlocked old layer replaced; conflict tokens kept from existing_work
        self.assertEqual(out_high['work_id'], 'keep_work_01')
        self.assertEqual(out_high['memory_revision'], 4)
        ids_high = [l['id'] for l in out_high['layers']]
        self.assertIn('deadbeef1234', ids_high)
        self.assertNotIn('11223344aabb', ids_high)
        kept = next(l for l in out_high['layers'] if l['id'] == 'deadbeef1234')
        self.assertTrue(kept['locked'])
        self.assertEqual(kept['text'], 'شعار يدوي مقفول')
        self.assertEqual((kept['x'], kept['y']), (28.0, 18.0))

        # Face avoidance + chest band clearance + right-button clearance (<85%)
        stat_low = next(l for l in out_low['layers'] if l.get('sourceMacroId') == 'stat1')
        self.assertLessEqual(stat_low['x'] + stat_low['width'] / 2.0, 85.0)
        # When face is at cy=49 (35..63%), card should place cleanly in upper band (y < 30%)!
        self.assertLess(stat_low['y'], 30.0)

        # Missing transcript emits warning without fabricating captions
        self.assertEqual(out_high['caption_track']['phrases'], [])
        self.assertTrue(any(w['code'] == 'missing_aligned_transcript' for w in out_high['warnings']))

        # Tall multi-line glassStat & calloutFrame maintain clean vertical breathing space above chest caption
        tall_spec = {
            'style_pack': 'glass-clarity',
            'aspect': '9:16',
            'clips': [{'id': 'c1', 'asset': 'a1', 'start': 0.0, 'end': 6.0}],
            'captions': {'enabled': True, 'source': 'aligned_transcript', 'y': 63.0},
            'beats': [
                {'id': 'tall_stat', 'macro': 'glass_stat_card', 'at': 0.5, 'duration': 2.0, 'value': '80%', 'label': 'من الإعلانات تفشل بسبب التكرار'},
                {'id': 'tall_call', 'macro': 'editorial_callout', 'at': 3.0, 'duration': 2.0, 'kicker': 'Meta Ads 2026', 'title': 'الموضوع مو بس جودة', 'subtitle': 'نوّع الزوايا قبل ما تزيد الميزانية'},
            ],
        }
        tall_out = sc.compile_edit_spec(tall_spec)
        cap_y = tall_out['caption_track']['y']
        for bid in ('tall_stat', 'tall_call'):
            card = next(l for l in tall_out['layers'] if l.get('sourceMacroId') == bid)
            if card['y'] < cap_y:
                self.assertLessEqual(card['y'] + card['height'] / 2.0, cap_y - 9.0, f'{bid} too close to chest caption')

    def test_surgical_patch_beat_and_dry_run_validator(self):
        transcripts = _sample_arabic_transcript()
        spec = {
            'style_pack': 'podcast-rhythm',
            'aspect': '9:16',
            'clips': [{'id': 'c1', 'asset': 'a_roll_01', 'start': 0.0, 'end': 10.5}],
            'captions': {'enabled': True, 'source': 'aligned_transcript'},
            'beats': [
                {'id': 'b_stat', 'macro': 'glass_stat_card', 'at_clip': 'c1', 'anchor_word': '80%', 'duration': 2.2, 'value': '80%', 'label': 'ميزانية مهدرة'},
                {'id': 'b_lt', 'macro': 'lower_third', 'at': 0.5, 'duration': 3.0, 'speaker_name': 'صادق عمار', 'role': 'مخرج'},
            ],
        }
        work = sc.compile_edit_spec(spec, aligned_transcripts=transcripts)
        # Simulate user manually tweaking the UNRELATED lower_third layer
        lt_orig = next(l for l in work['layers'] if l.get('sourceMacroId') == 'b_lt')
        lt_orig['role'] = 'مخرج ومؤسس (تعديل يدوي)'
        stat_before = next(l for l in work['layers'] if l.get('sourceMacroId') == 'b_stat')

        # Surgical patch on b_stat only (no aligned_transcripts re-passed!)
        patched = sc.patch_beat(work, 'b_stat', {'value': '85%', 'delay': 0.35, 'size_scale': 1.15})
        stat_after = next(l for l in patched['layers'] if l.get('sourceMacroId') == 'b_stat')
        lt_after = next(l for l in patched['layers'] if l.get('sourceMacroId') == 'b_lt')

        self.assertEqual(stat_after['value'], '85%')
        self.assertAlmostEqual(stat_after['start'], stat_before['start'] + 0.35, places=2)
        self.assertGreater(stat_after['fontSize'], stat_before['fontSize'])
        # Unrelated manual edit preserved untouched!
        self.assertEqual(lt_after['role'], 'مخرج ومؤسس (تعديل يدوي)')

        # Locking b_stat protects it from subsequent patch_beat calls
        stat_after['locked'] = True
        patched_locked = sc.patch_beat(patched, 'b_stat', {'value': '99%'})
        stat_still_locked = next(l for l in patched_locked['layers'] if l.get('sourceMacroId') == 'b_stat')
        self.assertEqual(stat_still_locked['value'], '85%')
        self.assertTrue(any(w['code'] == 'locked_layer_preserved' for w in patched_locked['warnings']))

        # Unknown beat_id raises pinpointed ValidationError
        with self.assertRaises(tv2.ValidationError) as ctx:
            sc.patch_beat(work, 'no_such_beat', {'value': '10%'})
        self.assertEqual(ctx.exception.item_id, 'no_such_beat')

        # Dry-run validate_edit_spec catches fabricated captions, bad pack, unknown clip, missing macro fields
        bad_spec = {
            'schema_version': 'sadeq.edit_spec.v1',
            'style_pack': 'unknown-pack',
            'clips': [{'id': 'c1', 'asset': 'a1', 'start': 5.0, 'end': 2.0}],
            'captions': {'enabled': True, 'source': 'aligned_transcript', 'phrases': [{'text': 'كلام مخترع'}]},
            'beats': [{'id': 'x1', 'macro': 'glass_stat_card', 'at_clip': 'missing_clip'}],
        }
        v = sc.validate_edit_spec(bad_spec)
        self.assertFalse(v['ok'])
        err_fields = {e['field'] for e in v['errors']}
        self.assertIn('style_pack', err_fields)
        self.assertIn('clips.end', err_fields)
        self.assertIn('captions.phrases', err_fields)
        self.assertIn('beats.at_clip', err_fields)
        self.assertIn('beats.value', err_fields)

    def test_arabic_article_glue_pacing_valleys_zoom_budget_and_clamping(self):
        # Test detached 'ال' article repair + prepositions (إلى / حتى / على / في)
        words = [
            {'text': 'نصل', 'start': 0.1, 'end': 0.4},
            {'text': 'معاً', 'start': 0.42, 'end': 0.7},
            {'text': 'إلى', 'start': 0.72, 'end': 0.9},
            {'text': 'ال', 'start': 0.92, 'end': 0.98},
            {'text': 'نتيجة', 'start': 1.00, 'end': 1.4},
            {'text': 'حتى', 'start': 1.42, 'end': 1.65},
            {'text': 'لو', 'start': 1.67, 'end': 1.85},
            {'text': 'الميزانية', 'start': 1.88, 'end': 2.35},
            {'text': 'بسيطة', 'start': 2.38, 'end': 2.80},
        ]
        spec = {
            'style_pack': 'studio-wall-depth',
            'aspect': '9:16',
            'clips': [
                {'id': 'c1', 'asset': 'a1', 'start': 0.0, 'end': 5.0},
                {'id': 'c2', 'asset': 'a1', 'start': 5.0, 'end': 10.0, 'transition_in': {'preset': 'light_leak_warm', 'duration': 0.3, 'sfx': 'whoosh_soft'}},
                {'id': 'c3', 'asset': 'a1', 'start': 10.0, 'end': 14.0},
            ],
            'captions': {'enabled': True, 'source': 'aligned_transcript'},
            'beats': [
                # Pack foreground cards wall-to-wall across 0..12s to trigger breathing valley warning
                {'id': 'k1', 'macro': 'glass_stat_card', 'at': 0.2, 'duration': 3.5, 'value': '1', 'label': 'أولاً'},
                {'id': 'k2', 'macro': 'glass_stat_card', 'at': 3.5, 'duration': 3.5, 'value': '2', 'label': 'ثانياً'},
                {'id': 'k3', 'macro': 'glass_stat_card', 'at': 6.8, 'duration': 3.5, 'value': '3', 'label': 'ثالثاً'},
                {'id': 'k4', 'macro': 'glass_stat_card', 'at': 10.0, 'duration': 5.5, 'value': '4', 'label': 'رابعاً'},  # extends past 14.0s -> beat_clamped!
                # 3 camera punch-ins inside 15s -> pacing_zoom_budget!
                {'id': 'z1', 'macro': 'camera_punch_in', 'at_clip': 'c1', 'offset': 0.5, 'scale': 1.12},
                {'id': 'z2', 'macro': 'camera_punch_in', 'at_clip': 'c2', 'offset': 0.5, 'scale': 1.12},
                {'id': 'z3', 'macro': 'camera_punch_in', 'at_clip': 'c3', 'offset': 0.5, 'scale': 1.12},
            ],
        }
        compiled = sc.compile_edit_spec(spec, aligned_transcripts={'a1': {'words': words}})
        # Detached 'ال' glued cleanly to 'نتيجة' -> 'النتيجة'
        cap_texts = [p['text'] for p in compiled['caption_track']['phrases']]
        self.assertTrue(any('النتيجة' in t for t in cap_texts), f'Expected glued النتيجة in {cap_texts}')
        for idx, phrase in enumerate(compiled['caption_track']['phrases'][:-1]):
            self.assertNotIn(phrase['words'][-1]['text'], {'إلى', 'حتى', 'لو', 'ال'})
        # Snake-case light_leak_warm mapped cleanly onto c1.transitionOut
        self.assertEqual(compiled['timeline'][0]['transitionOut']['type'], 'lightLeak')
        # Breathing valley, zoom budget, and out-of-bounds clamp warnings all reported
        codes = {w['code'] for w in compiled['warnings']}
        self.assertIn('pacing_breathing_valley', codes)
        self.assertIn('pacing_zoom_budget', codes)
        self.assertIn('beat_clamped', codes)
        k4 = next(l for l in compiled['layers'] if l.get('sourceMacroId') == 'k4')
        self.assertEqual(k4['end'], 14.0)


if __name__ == '__main__':
    unittest.main()
