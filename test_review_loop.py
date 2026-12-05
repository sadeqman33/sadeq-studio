"""Comprehensive tests for Sadeq Studio Timestamped Interactive Video Review & AI Feedback Loop."""
from __future__ import annotations

import json
import subprocess
import tempfile
import unittest
from pathlib import Path

import review_notes as rn

ROOT = Path(__file__).resolve().parent


def _sample_work() -> dict:
    """Multi-clip v2 work with varying clip speeds, captions, layers, audio, and edit_spec beats."""
    return {
        'schema_version': 'sadeq.timeline.v2',
        'style_pack': 'glass-clarity',
        'ratio': '9:16',
        'renderer': 'hybrid',
        'draft_reason': 'ريل شرح ميزة الذكاء الاصطناعي للمتاجر',
        'timeline': [
            {
                'id': 'c1',
                'asset': 'asset_intro_01',
                'start': 5.0,
                'end': 11.0,
                'speed': 1.5,  # timeline duration = 6.0 / 1.5 = 4.0s -> [0.0, 4.0)
                'text': '',
                'motion': 'inherit',
                'textY': 63.0,
                'mute': False,
                'camera': {
                    'mode': 'punchIn',
                    'scale': 1.12,
                    'at': 1.0,
                    'hold': 1.8,
                    'sourceMacroId': 'beat_zoom',
                },
            },
            {
                'id': 'c2',
                'asset': 'asset_body_02',
                'start': 10.0,
                'end': 14.0,
                'speed': 0.5,  # timeline duration = 4.0 / 0.5 = 8.0s -> [4.0, 12.0)
                'text': '',
                'motion': 'inherit',
                'textY': 63.0,
                'mute': False,
            },
            {
                'id': 'c3',
                'asset': 'asset_outro_03',
                'start': 2.0,
                'end': 5.0,
                'speed': 1.0,  # timeline duration = 3.0s -> [12.0, 15.0]
                'text': '',
                'motion': 'inherit',
                'textY': 63.0,
                'mute': False,
            },
        ],
        'v2_clips': [
            {
                'id': 'v2_broll_1',
                'asset': 'asset_product_broll',
                'start': 0.5,
                'end': 3.0,
                'at': 8.0,
                'duration': 2.5,
                'mode': 'pip',
                'sourceMacroId': 'beat_pip',
            },
        ],
        'caption_track': {
            'enabled': True,
            'theme': 'one_loud_word',
            'phrases': [
                {
                    'id': 'cap_0001',
                    'start': 0.2,
                    'end': 2.4,
                    'text': 'خلّي مبيعات متجرك تتضاعف',
                    'words': [
                        {'text': 'خلّي', 'start': 0.2, 'end': 0.6},
                        {'text': 'مبيعات', 'start': 0.6, 'end': 1.2},
                        {'text': 'متجرك', 'start': 1.2, 'end': 1.8},
                        {'text': 'تتضاعف', 'start': 1.8, 'end': 2.4},
                    ],
                },
                {
                    'id': 'cap_0002',
                    'start': 4.1,
                    'end': 7.0,
                    'text': 'أكثر من 300% نمو خلال شهر',
                    'words': [
                        {'text': 'أكثر', 'start': 4.1, 'end': 4.6},
                        {'text': 'من', 'start': 4.6, 'end': 4.9},
                        {'text': '300%', 'start': 4.9, 'end': 5.7},
                        {'text': 'نمو', 'start': 5.7, 'end': 6.3},
                        {'text': 'خلال', 'start': 6.3, 'end': 6.6},
                        {'text': 'شهر', 'start': 6.6, 'end': 7.0},
                    ],
                },
            ],
        },
        'layers': [
            {
                'id': 'lyr_hook',
                'type': 'depthTitle',
                'name': 'عنوان الهوك',
                'text': 'نمو حقيقي',
                'start': 0.0,
                'end': 2.5,
                'zPlane': 'behind_subject',
                'sourceMacroId': 'beat_hook',
                'enabled': True,
            },
            {
                'id': 'lyr_stat',
                'type': 'glassStat',
                'name': 'بطاقة الإحصائية',
                'value': '+300%',
                'label': 'زيادة الطلبات',
                'start': 4.0,
                'end': 7.5,
                'zPlane': 'foreground',
                'sourceMacroId': 'beat_stat',
                'enabled': True,
            },
            {
                'id': 'lyr_disabled',
                'type': 'text',
                'name': 'طبقة مخفية',
                'text': 'مخفي',
                'start': 4.0,
                'end': 7.5,
                'enabled': False,
            },
        ],
        'audio_tracks': {
            'music': {'enabled': True, 'volumeDb': -16.0, 'duckDb': -18.0},
            'sfx': [
                {
                    'id': 'sfx_1',
                    'preset': 'whoosh_soft',
                    'at': 4.05,
                    'volumeDb': -20.0,
                    'sourceMacroId': 'beat_stat',
                },
            ],
        },
        'edit_spec': {
            'schema_version': 'sadeq.edit_spec.v1',
            'style_pack': 'glass-clarity',
            'beats': [
                {
                    'id': 'beat_hook',
                    'macro': 'depth_hook_title',
                    'at': 0.0,
                    'duration': 2.5,
                    'headline': 'نمو حقيقي',
                },
                {
                    'id': 'beat_zoom',
                    'macro': 'camera_punch_in',
                    'at_clip': 'c1',
                    'at': 1.0,
                    'hold': 1.8,
                },
                {
                    'id': 'beat_stat',
                    'macro': 'glass_stat_card',
                    'at_clip': 'c2',
                    'anchor_word': '300%',
                    'value': '+300%',
                    'label': 'زيادة الطلبات',
                },
                {
                    'id': 'beat_pip',
                    'macro': 'pip_mode',
                    'at': 8.0,
                    'duration': 2.5,
                },
                {
                    'id': 'beat_outro_direct',
                    'macro': 'editorial_callout',
                    'at': 12.5,
                    'duration': 2.0,
                    'title': 'تواصل ويانا هسه',
                },
            ],
        },
    }


def _sample_project(pid: str = 'a1b2c3d4e5f6', wid: str = '112233445566') -> dict:
    return {
        'id': pid,
        'name': 'أكاديمية الذكاء الاصطناعي',
        'video_works': [
            {'id': wid, 'title': 'ريل نمو المتاجر — النسخة الأولى', 'created': 1700000000, 'updated': 1700000500},
        ],
    }


class ReviewNotesContextTests(unittest.TestCase):
    def test_multi_clip_speed_and_source_t_mapping(self) -> None:
        work = _sample_work()

        # Clip 0: [0.0, 4.0), src [5.0, 11.0], speed 1.5
        c0_start = rn.resolve_context_at_time(work, 0.0)
        self.assertEqual(c0_start['clip_index'], 0)
        self.assertEqual(c0_start['clip_id'], 'c1')
        self.assertEqual(c0_start['asset'], 'asset_intro_01')
        self.assertAlmostEqual(c0_start['source_t'], 5.0, places=4)

        c0_mid = rn.resolve_context_at_time(work, 2.25)
        self.assertEqual(c0_mid['clip_index'], 0)
        self.assertEqual(c0_mid['clip_id'], 'c1')
        self.assertAlmostEqual(c0_mid['source_t'], 5.0 + 2.25 * 1.5, places=4)  # 8.375

        # Exact boundary t=4.0 transitions cleanly to Clip 1 ([4.0, 12.0), src [10.0, 14.0], speed 0.5)
        c1_start = rn.resolve_context_at_time(work, 4.0)
        self.assertEqual(c1_start['clip_index'], 1)
        self.assertEqual(c1_start['clip_id'], 'c2')
        self.assertEqual(c1_start['asset'], 'asset_body_02')
        self.assertAlmostEqual(c1_start['source_t'], 10.0, places=4)

        c1_mid = rn.resolve_context_at_time(work, 6.5)
        self.assertEqual(c1_mid['clip_index'], 1)
        self.assertAlmostEqual(c1_mid['source_t'], 10.0 + 2.5 * 0.5, places=4)  # 11.25

        # Clip 2: [12.0, 15.0], src [2.0, 5.0], speed 1.0
        c2_end = rn.resolve_context_at_time(work, 15.0)
        self.assertEqual(c2_end['clip_index'], 2)
        self.assertEqual(c2_end['clip_id'], 'c3')
        self.assertEqual(c2_end['asset'], 'asset_outro_03')
        self.assertAlmostEqual(c2_end['source_t'], 5.0, places=4)

        # Past end of timeline
        past = rn.resolve_context_at_time(work, 19.5)
        self.assertIsNone(past['clip_index'])
        self.assertIsNone(past['clip_id'])
        self.assertIsNone(past['asset'])
        self.assertIsNone(past['source_t'])

    def test_caption_layers_beats_and_sfx_resolution(self) -> None:
        work = _sample_work()

        # At t=1.5: clip c1, caption cap_0001 (word 'متجرك'), layer lyr_hook, beats beat_hook + beat_zoom
        ctx1 = rn.resolve_context_at_time(work, 1.5)
        self.assertIsNotNone(ctx1['caption_phrase'])
        self.assertEqual(ctx1['caption_phrase']['id'], 'cap_0001')
        self.assertEqual(ctx1['caption_phrase']['active_word'], 'متجرك')
        self.assertEqual([l['id'] for l in ctx1['active_layers']], ['lyr_hook'])
        self.assertEqual(ctx1['active_layers'][0]['sourceMacroId'], 'beat_hook')
        self.assertEqual([b['id'] for b in ctx1['active_beats']], ['beat_hook', 'beat_zoom'])

        # At t=4.25: clip c2, caption cap_0002, layer lyr_stat (NOT disabled lyr_disabled!), beat_stat, sfx_1
        ctx2 = rn.resolve_context_at_time(work, 4.25)
        self.assertEqual(ctx2['clip_id'], 'c2')
        self.assertAlmostEqual(ctx2['source_t'], 10.125, places=4)
        self.assertEqual(ctx2['caption_phrase']['id'], 'cap_0002')
        self.assertEqual([l['id'] for l in ctx2['active_layers']], ['lyr_stat'])
        self.assertEqual(ctx2['active_layers'][0]['type'], 'glassStat')
        self.assertEqual(ctx2['active_layers'][0]['name'], 'بطاقة الإحصائية')
        self.assertEqual([b['id'] for b in ctx2['active_beats']], ['beat_stat'])
        self.assertEqual(len(ctx2['active_sfx']), 1)
        self.assertEqual(ctx2['active_sfx'][0]['preset'], 'whoosh_soft')

        # At t=9.0: inside c2 AFTER lyr_stat ended at 7.5 -> beat_stat must NOT leak, beat_pip IS active!
        ctx3 = rn.resolve_context_at_time(work, 9.0)
        self.assertEqual([b['id'] for b in ctx3['active_beats']], ['beat_pip'])
        self.assertEqual(len(ctx3['active_v2_clips']), 1)
        self.assertEqual(ctx3['active_v2_clips'][0]['id'], 'v2_broll_1')

        # At t=13.0: direct edit_spec beat without a compiled layer still matches!
        ctx4 = rn.resolve_context_at_time(work, 13.0)
        self.assertEqual([b['id'] for b in ctx4['active_beats']], ['beat_outro_direct'])
        self.assertIsNone(ctx4['caption_phrase'])

        # Disabled caption_track returns None for caption_phrase
        work_nocap = json.loads(json.dumps(work))
        work_nocap['caption_track']['enabled'] = False
        self.assertIsNone(rn.resolve_context_at_time(work_nocap, 1.5)['caption_phrase'])

    def test_resolve_context_invalid_timestamp_raises(self) -> None:
        with self.assertRaises(ValueError):
            rn.resolve_context_at_time(_sample_work(), -0.5)
        with self.assertRaises(ValueError):
            rn.resolve_context_at_time(_sample_work(), float('nan'))

    def test_real_style_compiler_output_context_and_brief(self) -> None:
        import style_compiler

        spec = {
            'schema_version': 'sadeq.edit_spec.v1',
            'style_pack': 'glass-clarity',
            'aspect': '9:16',
            'clips': [
                {'id': 'c1', 'asset': 'a1', 'start': 1.0, 'end': 7.0, 'role': 'a_roll'},
            ],
            'captions': {'source': 'aligned_transcript', 'theme': 'one_loud_word'},
            'beats': [
                {'id': 'b_hook', 'macro': 'depth_hook_title', 'at': 0.0, 'duration': 2.0, 'headline': 'سر النجاح'},
                {'id': 'b_stat', 'macro': 'glass_stat_card', 'at_clip': 'c1', 'anchor_word': '300%', 'duration': 2.5, 'value': '+300%', 'label': 'نمو المبيعات'},
            ],
        }
        transcripts = {
            'a1': {
                'words': [
                    {'text': 'النتيجة', 'start': 1.2, 'end': 1.8},
                    {'text': 'وصلت', 'start': 1.9, 'end': 2.4},
                    {'text': '300%', 'start': 3.5, 'end': 4.1, 'emphasis': 0.9},
                    {'text': 'بشهر', 'start': 4.2, 'end': 4.8},
                    {'text': 'واحد', 'start': 4.9, 'end': 5.4},
                ],
            },
        }
        compiled_work = style_compiler.compile_edit_spec(spec, aligned_transcripts=transcripts)
        # Word '300%' was at source 3.5s -> timeline 2.5s (since clip starts at source 1.0s)
        ctx = rn.resolve_context_at_time(compiled_work, 2.75)
        self.assertEqual(ctx['clip_index'], 0)
        self.assertEqual(ctx['clip_id'], 'c1')
        self.assertAlmostEqual(ctx['source_t'], 3.75, places=3)
        self.assertIsNotNone(ctx['caption_phrase'])
        self.assertIn('300%', ctx['caption_phrase']['text'])
        self.assertIn('b_stat', [b['id'] for b in ctx['active_beats']])
        self.assertTrue(any(l['sourceMacroId'] == 'b_stat' and l['type'] == 'glassStat' for l in ctx['active_layers']))

        with tempfile.TemporaryDirectory() as tmp:
            note = rn.add_note(tmp, 'proj00000001', 'work00000001', compiled_work, 2.75, 'ارفع البطاقة شوية', category='card', x=48, y=32)
            rev = rn.load_review(tmp, 'proj00000001', 'work00000001')
            brief = rn.build_agent_brief({'id': 'proj00000001', 'name': 'مشروع تجريبي'}, compiled_work, rev)
            self.assertEqual(brief['open_count'], 1)
            self.assertIn(note['id'], brief['prompt_ar'])
            self.assertIn('b_stat', brief['prompt_ar'])
            self.assertIn('glass_stat_card', brief['prompt_ar'])


class ReviewNotesPersistenceCrudTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.data_dir = Path(self._tmp.name)
        self.pid = 'a1b2c3d4e5f6'
        self.wid = '112233445566'
        self.work = _sample_work()

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_empty_load_and_path_traversal_guard(self) -> None:
        rev = rn.load_review(self.data_dir, self.pid, self.wid)
        self.assertEqual(rev['schema_version'], 1)
        self.assertEqual(rev['project_id'], self.pid)
        self.assertEqual(rev['work_id'], self.wid)
        self.assertFalse(rev['approved'])
        self.assertIsNone(rev['approved_at'])
        self.assertIsNone(rev['approved_export'])
        self.assertEqual(rev['notes'], [])
        # Loading non-existent review does not create files
        self.assertFalse(rn.review_path(self.data_dir, self.pid, self.wid).exists())

        for bad in ('../escape', 'a/b', '', 'bad id', '..'):
            with self.assertRaises(ValueError):
                rn.review_path(self.data_dir, bad, self.wid)
            with self.assertRaises(ValueError):
                rn.review_path(self.data_dir, self.pid, bad)

    def test_crud_atomic_persistence_and_work_isolation(self) -> None:
        n1 = rn.add_note(
            self.data_dir, self.pid, self.wid, self.work,
            t=4.25,
            text='كبّر الكارت هنا وخفف صوت الموسيقى',
            category='card',
            x=52.0,
            y=38.0,
            export_version='20261205-001',
        )
        self.assertTrue(n1['id'].startswith('rn_'))
        self.assertEqual(n1['status'], 'open')
        self.assertEqual(n1['category'], 'card')
        self.assertEqual(n1['x'], 52.0)
        self.assertEqual(n1['y'], 38.0)
        self.assertEqual(n1['context']['clip_id'], 'c2')
        self.assertEqual(n1['context']['active_beats'][0]['id'], 'beat_stat')

        # File stored strictly under <data_dir>/<pid>/works/<wid>/review_notes.json with zero leftover .tmp files
        path = rn.review_path(self.data_dir, self.pid, self.wid)
        self.assertTrue(path.is_file())
        self.assertEqual(list(path.parent.glob('*.tmp')), [])

        # Another work in the same project stays completely independent
        other_wid = '665544332211'
        self.assertEqual(rn.load_review(self.data_dir, self.pid, other_wid)['notes'], [])

        # Add second note with end_t range
        n2 = rn.add_note(
            self.data_dir, self.pid, self.wid, self.work,
            t=1.5,
            end_t=2.2,
            text='عدّل كلمة متجرك بالكابشن',
            category='caption',
            export_version='20261205-001',
        )
        self.assertEqual(n2['end_t'], 2.2)

        # Update note text, category, and timestamp (with context refresh)
        updated = rn.update_note(
            self.data_dir, self.pid, self.wid, n1['id'],
            text='كبّر بطاقة الإحصائية 15% وخفف الموسيقى',
            category='audio',
            t=13.0,
            work=self.work,
        )
        self.assertEqual(updated['category'], 'audio')
        self.assertEqual(updated['context']['clip_id'], 'c3')
        self.assertEqual(updated['context']['active_beats'][0]['id'], 'beat_outro_direct')

        # Resolve single note, verify resolved_at & resolution, then reopen it!
        after_res = rn.resolve_notes(
            self.data_dir, self.pid, self.wid, [n1['id']], resolution='تم تكبير الكارت وخفض الموسيقى -4dB'
        )
        r_n1 = next(n for n in after_res['notes'] if n['id'] == n1['id'])
        self.assertEqual(r_n1['status'], 'resolved')
        self.assertEqual(r_n1['resolution'], 'تم تكبير الكارت وخفض الموسيقى -4dB')
        self.assertIsNotNone(r_n1['resolved_at'])

        # Re-open via resolve_notes(reopen=True)
        after_reopen = rn.resolve_notes(self.data_dir, self.pid, self.wid, [n1['id']], reopen=True)
        ro_n1 = next(n for n in after_reopen['notes'] if n['id'] == n1['id'])
        self.assertEqual(ro_n1['status'], 'open')
        self.assertIsNone(ro_n1['resolved_at'])
        self.assertIsNone(ro_n1['resolution'])

        # Resolve via update_note & batch resolve
        rn.resolve_notes(self.data_dir, self.pid, self.wid, [n1['id'], n2['id']], resolution='دفعة واحدة')
        reloaded = rn.load_review(self.data_dir, self.pid, self.wid)
        self.assertTrue(all(n['status'] == 'resolved' for n in reloaded['notes']))

        # Delete note
        after_del = rn.delete_note(self.data_dir, self.pid, self.wid, n2['id'])
        self.assertEqual(len(after_del['notes']), 1)
        self.assertEqual(after_del['notes'][0]['id'], n1['id'])

        with self.assertRaises(ValueError):
            rn.delete_note(self.data_dir, self.pid, self.wid, 'rn_missing')

    def test_validation_guards_on_add_and_update(self) -> None:
        with self.assertRaises(ValueError):
            rn.add_note(self.data_dir, self.pid, self.wid, self.work, 1.0, '   ')
        with self.assertRaises(ValueError):
            rn.add_note(self.data_dir, self.pid, self.wid, self.work, 1.0, 'نص', category='invalid_cat')
        with self.assertRaises(ValueError):
            rn.add_note(self.data_dir, self.pid, self.wid, self.work, 2.0, 'نص', end_t=1.0)
        with self.assertRaises(ValueError):
            rn.add_note(self.data_dir, self.pid, self.wid, self.work, 2.0, 'نص', x=120.0, y=50.0)
        with self.assertRaises(ValueError):
            rn.add_note(self.data_dir, self.pid, self.wid, self.work, -1.0, 'نص')

    def test_approval_toggle_and_persistence(self) -> None:
        approved = rn.set_approval(self.data_dir, self.pid, self.wid, approved=True, export_version='20261205-v2')
        self.assertTrue(approved['approved'])
        self.assertEqual(approved['approved_export'], '20261205-v2')
        self.assertIsNotNone(approved['approved_at'])

        persisted = rn.load_review(self.data_dir, self.pid, self.wid)
        self.assertTrue(persisted['approved'])
        self.assertEqual(persisted['approved_export'], '20261205-v2')

        unapproved = rn.set_approval(self.data_dir, self.pid, self.wid, approved=False)
        self.assertFalse(unapproved['approved'])
        self.assertIsNone(unapproved['approved_at'])
        self.assertIsNone(unapproved['approved_export'])

    def test_build_agent_brief_arabic_prompt(self) -> None:
        proj = _sample_project(self.pid, self.wid)
        n_late = rn.add_note(
            self.data_dir, self.pid, self.wid, self.work,
            t=4.25, text='كبّر الكارت هنا وخفف صوت الموسيقى',
            category='card', x=52.0, y=38.0, export_version='20261205-v1',
        )
        n_early = rn.add_note(
            self.data_dir, self.pid, self.wid, self.work,
            t=1.5, text='بدّل لون الكلمة البارزة',
            category='caption', export_version='20261205-v1',
        )
        n_done = rn.add_note(
            self.data_dir, self.pid, self.wid, self.work,
            t=13.0, text='تعديل قديم منجز',
            category='general',
        )
        rn.resolve_notes(self.data_dir, self.pid, self.wid, [n_done['id']], resolution='تم')
        rev = rn.load_review(self.data_dir, self.pid, self.wid)

        brief = rn.build_agent_brief(proj, self.work, rev)
        self.assertEqual(brief['open_count'], 2)
        self.assertEqual(brief['total_count'], 3)
        self.assertFalse(brief['approved'])
        # Chronological ordering: 1.5s comes before 4.25s
        self.assertEqual([n['id'] for n in brief['notes_with_context']], [n_early['id'], n_late['id']])

        prompt = brief['prompt_ar']
        self.assertIn('أكاديمية الذكاء الاصطناعي', prompt)
        self.assertIn('ريل نمو المتاجر — النسخة الأولى', prompt)
        self.assertIn('glass-clarity', prompt)
        self.assertIn('00:01.50', prompt)
        self.assertIn('00:04.25', prompt)
        self.assertIn('كارت وموشن', prompt)
        self.assertIn('كابشن', prompt)
        self.assertIn('X=52.0% Y=38.0%', prompt)
        self.assertIn('كبّر الكارت هنا وخفف صوت الموسيقى', prompt)
        self.assertIn('beat_stat', prompt)
        self.assertIn('lyr_stat', prompt)
        self.assertIn('خلّي مبيعات متجرك تتضاعف', prompt)
        self.assertIn(n_late['id'], prompt)
        self.assertNotIn('تعديل قديم منجز', prompt)

        # Resolve all & approve -> clean approved brief
        rn.resolve_notes(self.data_dir, self.pid, self.wid, [n_early['id'], n_late['id']], resolution='خلصت')
        rev_ok = rn.set_approval(self.data_dir, self.pid, self.wid, approved=True, export_version='20261205-v2')
        brief_ok = rn.build_agent_brief(proj, self.work, rev_ok)
        self.assertEqual(brief_ok['open_count'], 0)
        self.assertTrue(brief_ok['approved'])
        self.assertIn('معتمد', brief_ok['prompt_ar'])
        self.assertIn('20261205-v2', brief_ok['prompt_ar'])


class ReviewFrontendContractTests(unittest.TestCase):
    def test_review_js_syntax_check_with_node(self) -> None:
        res = subprocess.run(
            ['node', '--check', str(ROOT / 'review.js')],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(res.returncode, 0, msg=f'node --check review.js failed:\n{res.stderr}')

    def test_review_js_helpers_match_python_context_and_routes(self) -> None:
        work_json = json.dumps(_sample_work(), ensure_ascii=False)
        script = f"""
const assert = require('node:assert/strict');
const h = require('./review.js');

assert.deepEqual(h.parseReviewRoute('/review/a1b2c3d4e5f6/112233445566', ''), {{
  pid: 'a1b2c3d4e5f6',
  wid: '112233445566',
}});
assert.deepEqual(h.parseReviewRoute('/review', '?project=proj_99&work=work_77'), {{
  pid: 'proj_99',
  wid: 'work_77',
}});
assert.equal(h.formatTimecode(0), '00:00.00');
assert.equal(h.formatTimecode(64.25), '01:04.25');
assert.equal(h.FRAME_STEP, 0.033);
assert.equal(h.BIG_STEP, 1.0);

const work = {work_json};
const c0 = h.resolveContextAtTime(work, 2.25);
assert.equal(c0.clip_index, 0);
assert.equal(c0.clip_id, 'c1');
assert.equal(c0.source_t, 8.375);
assert.equal(c0.caption_phrase.id, 'cap_0001');

const c1 = h.resolveContextAtTime(work, 4.25);
assert.equal(c1.clip_index, 1);
assert.equal(c1.clip_id, 'c2');
assert.equal(c1.source_t, 10.125);
assert.equal(c1.caption_phrase.id, 'cap_0002');
assert.deepEqual(c1.active_layers.map((l) => l.id), ['lyr_stat']);
assert.deepEqual(c1.active_beats.map((b) => b.id), ['beat_stat']);

const beats = h.extractBeatWindows(work);
assert.ok(beats.length >= 2);
"""
        res = subprocess.run(
            ['node', '-e', script],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(res.returncode, 0, msg=f'review.js helper assertions failed:\n{res.stderr}')

    def test_review_html_rtl_dom_and_actions_contract(self) -> None:
        html = (ROOT / 'review.html').read_text(encoding='utf-8')
        self.assertIn('<html lang="ar" dir="rtl">', html)
        self.assertIn('href="/review.css"', html)
        self.assertIn('src="/review.js"', html)
        # Standalone local assets only (no external CDN script/css links)
        self.assertNotIn('https://', html)
        self.assertNotIn('http://', html)

        # Required header/footer actions
        for required_label in (
            'نسخ ملاحظات للذكاء الاصطناعي',
            'اعتماد العمل (Approve)',
            'تحميل MP4',
            'فتح بالتايملاين',
        ):
            self.assertIn(required_label, html)

        # Required 6 Arabic category chips
        for cat_code, cat_ar in rn.CATEGORY_LABELS_AR.items():
            self.assertIn(f'data-category="{cat_code}"', html)
            self.assertIn(cat_ar, html)

        # Required interactive DOM IDs (player, version switcher, compare, pinning, rail, context pill, open/resolved tabs)
        for dom_id in (
            'reviewVideo',
            'pinOverlay',
            'draftPinMarker',
            'versionPills',
            'compareToggleBtn',
            'compareBeforeVideo',
            'compareAfterVideo',
            'timelineRail',
            'railNotePins',
            'railBeats',
            'contextPill',
            'notesFilterTabs',
            'notesList',
            'copyPromptBtn',
            'approveBtn',
            'downloadMp4Btn',
            'openTimelineBtn',
        ):
            self.assertIn(f'id="{dom_id}"', html)

        # Local-only guarantee (never external publish)
        self.assertIn('لا يوجد نشر خارجي', html)

    def test_review_js_endpoints_shortcuts_and_safe_dom(self) -> None:
        js = (ROOT / 'review.js').read_text(encoding='utf-8')
        # Exact API endpoint contract for Wave 3B
        for token in (
            "'/api/review/'",
            "'/note'",
            "'/resolve'",
            "'/delete'",
            "'/approve'",
            "'/api/status/'",
            "'/?project='",
            "'&work='",
        ):
            self.assertIn(token, js)

        # Keyboard shortcuts & frame step
        for key_token in ("'Space'", "'ArrowRight'", "'ArrowLeft'", "'KeyN'", 'FRAME_STEP = 0.033', 'BIG_STEP = 1.0'):
            self.assertIn(key_token, js)

        # Safe DOM construction without innerHTML injection risks
        self.assertNotIn('innerHTML', js)

    def test_review_css_dark_editorial_and_local_font(self) -> None:
        css = (ROOT / 'review.css').read_text(encoding='utf-8')
        self.assertIn("url('/font-alexandria.ttf')", css)
        self.assertIn('--studio-bg', css)
        self.assertIn('@keyframes pinPulse', css)
        self.assertIn('prefers-reduced-motion', css)
        for cat in rn.CATEGORIES:
            self.assertIn(f'--cat-{cat}', css)


if __name__ == '__main__':
    unittest.main()
