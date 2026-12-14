import copy
import hashlib
import io
import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from contextlib import redirect_stdout
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

import creation
import launch_local
import project_memory as pm
import render_settings as rs
import server
import reference_gateway as rg
import style_extractor as sx
import style_packs as sp
import video_library as vl
import video_works as works
import vision_cutout as vc
import vision_ocr as vocr
import workflow


class BackendIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.old_data = server.DATA
        server.DATA = self.root / 'data'
        server.DATA.mkdir(parents=True, exist_ok=True)

        self.src = self.root / 'source'
        self.src.mkdir(parents=True, exist_ok=True)
        self.clip1 = self.src / 'speaker_intro.mp4'
        self.clip2 = self.src / 'broll_product.mp4'
        server.command([
            server.FFMPEG, '-v', 'error',
            '-f', 'lavfi', '-i', 'color=c=#182433:s=360x640:r=30:d=2.2',
            '-f', 'lavfi', '-i', 'sine=frequency=440:duration=2.2',
            '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-shortest',
            '-y', str(self.clip1),
        ])
        server.command([
            server.FFMPEG, '-v', 'error',
            '-f', 'lavfi', '-i', 'color=c=#332218:s=360x640:r=30:d=1.6',
            '-f', 'lavfi', '-i', 'sine=frequency=520:duration=1.6',
            '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-shortest',
            '-y', str(self.clip2),
        ])
        self.clip1_hash = hashlib.sha256(self.clip1.read_bytes()).hexdigest()
        self.clip2_hash = hashlib.sha256(self.clip2.read_bytes()).hexdigest()

        self.p = server.create('أكاديمية صادق', str(self.src))
        self.p['analysis_at'] = 1
        self.p['profile']['colors'] = ['#112233', '#FF6600']
        pm.pin(self.p, {
            'about': 'أكاديمية صادق لتعليم صناعة الفيديو',
            'offers': 'دورة المونتاج السريع بالذكاء الاصطناعي',
            'voice': 'عراقي طبيعي واضح',
            'style': 'تباين نظيف وحديث',
        })
        pm.set_notes(self.p, 'استخدم مصطلحات Meta Ads و Remotion بشكل دقيق')

        # Seed cached transcript + visual analysis for clip1 (speaker_intro.mp4)
        self.aid1 = next(a['id'] for a in self.p['assets'] if a['name'] == 'speaker_intro.mp4')
        self.aid2 = next(a['id'] for a in self.p['assets'] if a['name'] == 'broll_product.mp4')
        a1 = next(a for a in self.p['assets'] if a['id'] == self.aid1)
        a2 = next(a for a in self.p['assets'] if a['id'] == self.aid2)
        a1.update(server.probe(Path(a1['path'])))
        a2.update(server.probe(Path(a2['path'])))

        self.sample_transcript = {
            'status': 'transcribed',
            'engine': 'test-asr',
            'reviewed': False,
            'language': 'ar',
            'duration': 2.2,
            'text': 'إعلان اليوم يختصر 80% من وقت المونتاج',
            'segments': [{
                'start': 0.1,
                'end': 2.0,
                'text': 'إعلان اليوم يختصر 80% من وقت المونتاج',
                'words': [
                    {'start': 0.10, 'end': 0.42, 'text': 'إعلان', 'emphasis': 0.85},
                    {'start': 0.43, 'end': 0.72, 'text': 'اليوم', 'emphasis': 0.30},
                    {'start': 0.75, 'end': 1.10, 'text': 'يختصر', 'emphasis': 0.55},
                    {'start': 1.12, 'end': 1.45, 'text': '80%', 'emphasis': 0.95},
                    {'start': 1.47, 'end': 1.62, 'text': 'من', 'emphasis': 0.15},
                    {'start': 1.63, 'end': 1.80, 'text': 'وقت', 'emphasis': 0.40},
                    {'start': 1.81, 'end': 2.00, 'text': 'المونتاج', 'emphasis': 0.88},
                ],
            }],
            'uncertain': [],
            'speech_intervals': [[0.1, 2.0]],
            'prosody': {
                'prosody_summary': {'word_count': 7, 'emphasis_peaks': 2, 'pace_label': 'balanced_iraqi'},
                'emphasis_words': [{'text': '80%', 'emphasis': 0.95}, {'text': 'المونتاج', 'emphasis': 0.88}],
                'annotated_transcript': '[0.10-2.00] إعلان اليوم يختصر **80%** من وقت **المونتاج**',
            },
        }
        self.p['video_analyses'][self.aid1] = {
            'asset': self.aid1,
            'name': a1['name'],
            'fingerprint': vl.fingerprint(a1),
            'status': 'complete',
            'at': 10.0,
            'transcript': copy.deepcopy(self.sample_transcript),
            'analysis': {
                'summary': 'متحدث يشرح تسريع مونتاج إعلانات ميتا في الاستوديو',
                'topics': ['إعلانات ميتا', 'توفير الوقت'],
                'visual_style': ['إضاءة استوديو دافئة'],
                'visible_text': ['Sadeq Studio'],
                'speech_notes': ['نبرة واثقة'],
                'uncertainties': [],
            },
        }
        self.p['video_analyses'][self.aid2] = {
            'asset': self.aid2,
            'name': a2['name'],
            'fingerprint': vl.fingerprint(a2),
            'status': 'complete',
            'at': 10.0,
            'transcript': {'status': 'no_speech_detected', 'segments': [], 'uncertain': [], 'engine': 'test-asr', 'reviewed': False},
            'analysis': {
                'summary': 'لقطة قريبة للمنتج على طاولة خشبية',
                'topics': ['عرض منتج', 'تفاصيل خامة'],
                'visual_style': ['تباين عالي'],
                'visible_text': [],
                'speech_notes': [],
                'uncertainties': [],
            },
        }
        server.save(self.p)

        self.http = ThreadingHTTPServer(('127.0.0.1', 0), server.H)
        self.thread = threading.Thread(target=self.http.serve_forever, daemon=True)
        self.thread.start()
        self.base = f'http://127.0.0.1:{self.http.server_port}'
        self.client = workflow.StudioClient(self.base)

    def tearDown(self):
        self.http.shutdown()
        self.http.server_close()
        self.thread.join()
        server.JOBS.pop(self.p['id'], None)
        server.STATUS_CACHE.clear()
        server.DATA = self.old_data
        self.tmp.cleanup()

    def _raw_request(self, path, data=None, headers=None, method=None):
        req_headers = dict(headers or {})
        body = None
        if data is not None:
            body = json.dumps(data, ensure_ascii=False).encode()
            req_headers.setdefault('Content-Type', 'application/json')
            req_headers.setdefault('Origin', self.base)
        elif method and method.upper() != 'GET':
            req_headers.setdefault('Origin', self.base)
        req = urllib.request.Request(self.base + path, data=body, headers=req_headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                return resp.status, dict(resp.headers), resp.read()
        except urllib.error.HTTPError as e:
            return e.code, dict(e.headers), e.read()

    def _run_cli(self, *cli_args):
        buf = io.StringIO()
        with redirect_stdout(buf):
            workflow.main(['--url', self.base, *cli_args])
        return json.loads(buf.getvalue())

    def _sample_spec_payload(self, *, dry_run=False, include_tokens=True, overrides=None):
        ctx = self.client.context(self.p['id'], [self.aid1, self.aid2])
        spec = {
            'schema_version': 'sadeq.edit_spec.v1',
            'style_pack': 'studio-wall-depth',
            'aspect': '9:16',
            'renderer': 'hybrid',
            'clips': [
                {'id': 'c1', 'asset': self.aid1, 'start': 0.0, 'end': 2.0},
            ],
            'captions': {'enabled': True, 'source': 'aligned_transcript', 'max_words_per_chunk': 3},
            'beats': [
                {'id': 'b1', 'macro': 'glass_stat_card', 'at': 0.4, 'duration': 1.1, 'value': '80%', 'label': 'توفير بالوقت'},
                {'id': 'b2', 'macro': 'editorial_callout', 'at': 1.2, 'duration': 0.7, 'title': 'مونتاج سريع'},
            ],
        }
        payload = {
            'project_id': self.p['id'],
            'dry_run': dry_run,
            'spec': spec,
        }
        if include_tokens:
            payload.update({
                'memory_revision': ctx['memory_revision'],
                'base_fingerprint': ctx['base_fingerprint'],
                'work_id': ctx['active_work_id'],
                'asset_fingerprints': ctx['asset_fingerprints'],
            })
        if overrides:
            payload.update(overrides)
        return payload

    def test_fonts_and_safe_font_file_serving(self):
        all_fonts = self.client.call('/api/fonts')
        self.assertGreater(all_fonts['count'], 0)
        self.assertEqual(all_fonts['font_file_endpoint'], '/api/font-file')
        arabic_fonts = self.client.call('/api/fonts?arabic_only=1')
        self.assertTrue(all(f['arabic'] for f in arabic_fonts['fonts']))
        families = {f['family'] for f in arabic_fonts['fonts']}
        self.assertIn('Alexandria', families)

        status, headers, raw = self._raw_request('/api/font-file?name=Alexandria&weight=700')
        self.assertEqual(status, 200)
        self.assertIn(headers.get('Content-Type', ''), ('font/ttf', 'font/otf', 'font/woff2'))
        self.assertGreater(len(raw), 1024)

        # Reject path traversal and nonexistent fonts
        for bad in ['/api/font-file', '/api/font-file?name=../../etc/passwd', '/api/font-file?name=NoSuchFontXYZ999']:
            st, _, _ = self._raw_request(bad)
            self.assertEqual(st, 400)

    def test_style_packs_and_project_memory_brand_isolation(self):
        generic = self.client.call('/api/style-packs')
        self.assertEqual(generic['count'], 12)
        ids = [pack['id'] for pack in generic['style_packs']]
        self.assertEqual(tuple(ids), sp.STYLE_PACK_IDS)
        self.assertEqual(generic['style_packs'][0]['palette']['accent_source'], 'neutral_fallback')

        # Project A has #112233 / #FF6600
        proj_a = self.client.call(f'/api/style-packs?project={self.p["id"]}')
        self.assertEqual(proj_a['project_id'], self.p['id'])
        self.assertEqual(proj_a['style_packs'][0]['palette']['brand_primary'], '#112233')
        self.assertEqual(proj_a['style_packs'][0]['palette']['primary_accent'], '#FF6600')

        # Project B has its own independent colors (#0B3D2E / #E8C547) — zero bleed
        other = server.create('مشروع ثاني', str(self.src))
        other['profile']['colors'] = ['#0B3D2E', '#E8C547']
        server.save(other)
        proj_b = self.client.call(f'/api/style-packs?project={other["id"]}')
        self.assertEqual(proj_b['style_packs'][0]['palette']['brand_primary'], '#0B3D2E')
        self.assertEqual(proj_b['style_packs'][0]['palette']['primary_accent'], '#E8C547')

    def test_compile_spec_dry_run_conflict_tokens_locked_layers_and_work_roundtrip(self):
        # 1. Dry-run catches fabricated inline caption phrases & unknown style pack with pinpointed errors
        bad_payload = self._sample_spec_payload(dry_run=True)
        bad_payload['spec']['style_pack'] = 'nonexistent-pack'
        bad_payload['spec']['captions']['phrases'] = [{'start': 0, 'end': 1, 'text': 'كلام مخترع'}]
        bad_res = self.client.call('/api/compile-spec', bad_payload)
        self.assertFalse(bad_res['ok'])
        self.assertTrue(bad_res['errors'])
        self.assertIsNone(bad_res['work'])
        self.assertEqual(server.project(self.p['id'])['timeline'], [])

        # 2. Dry-run succeeds without mutating project on disk
        dry_res = self.client.call('/api/compile-spec', self._sample_spec_payload(dry_run=True))
        self.assertTrue(dry_res['ok'])
        self.assertEqual(dry_res['errors'], [])
        self.assertIsInstance(dry_res['compiled_ms'], (int, float))
        self.assertTrue(dry_res['work']['caption_track']['phrases'])
        self.assertEqual(server.project(self.p['id'])['timeline'], [])

        # 3. Conflict-token enforcement on real write
        base_payload = self._sample_spec_payload(dry_run=False)
        for field, bad_val in [
            ('memory_revision', 999),
            ('base_fingerprint', 'stale-fp'),
            ('work_id', 'aaaaaaaaaaaa'),
            ('asset_fingerprints', {self.aid1: 'wrong-sha'}),
        ]:
            bad_tok = copy.deepcopy(base_payload)
            bad_tok[field] = bad_val
            st, _, body = self._raw_request('/api/compile-spec', bad_tok)
            self.assertEqual(st, 400, f'expected 400 for bad {field}')
            parsed = json.loads(body)
            self.assertFalse(parsed['ok'])

        # Busy job guard
        server.JOBS[self.p['id']] = {'running': True}
        with self.assertRaisesRegex(ValueError, 'الحالية'):
            self.client.call('/api/compile-spec', base_payload)
        server.JOBS.pop(self.p['id'])

        # 4. Valid compile persists Timeline v2 fields into a new editable work
        res = self.client.call('/api/compile-spec', base_payload)
        self.assertTrue(res['ok'])
        self.assertEqual(res['errors'], [])
        self.assertGreaterEqual(res['compiled_ms'], 0.0)
        wid1 = res['work_id']
        saved = server.project(self.p['id'])
        self.assertEqual(saved['style_pack'], 'studio-wall-depth')
        self.assertEqual(saved['renderer'], 'hybrid')
        self.assertTrue(saved['caption_track']['phrases'])
        self.assertIsInstance(saved['film_finish'], dict)
        self.assertIsInstance(saved['edit_spec'], dict)
        self.assertIsInstance(saved['audio_tracks'], dict)

        # 5. Add a manual locked: true layer and recompile same work -> locked layer MUST survive!
        manual_locked = {
            'id': 'deadbeef1234',
            'type': 'text',
            'name': 'قفل يدوي',
            'text': 'ملاحظة ثابتة',
            'start': 0.0,
            'end': 1.0,
            'x': 25.0,
            'y': 20.0,
            'width': 35.0,
            'font': 'Alexandria',
            'fontSize': 48.0,
            'color': '#FFFFFF',
            'locked': True,
            'enabled': True,
        }
        saved['layers'].append(manual_locked)
        server.save(saved)

        re_payload = self._sample_spec_payload(dry_run=False)
        re_payload['spec']['style_pack'] = 'glass-clarity'
        re_res = self.client.call('/api/compile-spec', re_payload)
        self.assertTrue(re_res['ok'])
        self.assertEqual(re_res['work_id'], wid1)
        after = server.project(self.p['id'])
        self.assertEqual(after['style_pack'], 'glass-clarity')
        locked_found = [l for l in after['layers'] if l.get('id') == 'deadbeef1234']
        self.assertEqual(len(locked_found), 1)
        self.assertTrue(locked_found[0]['locked'])
        self.assertEqual(locked_found[0]['text'], 'ملاحظة ثابتة')

        # 6. Create a second independent work via /api/work-new, then switch back via /api/work-open & test /api/undo
        w2 = self.client.call('/api/work-new', {'id': self.p['id'], 'title': 'مسودة فاضية'})
        self.assertIsNone(w2.get('style_pack'))
        self.assertIsNone(w2.get('caption_track'))
        self.assertEqual(w2.get('v2_clips'), [])

        reopened = self.client.call('/api/work-open', {'id': self.p['id'], 'work_id': wid1})
        self.assertEqual(reopened['style_pack'], 'glass-clarity')
        self.assertTrue(reopened['caption_track']['phrases'])
        self.assertTrue(any(l['id'] == 'deadbeef1234' for l in reopened['layers']))

        undone = self.client.call('/api/undo', {'id': self.p['id']})
        self.assertEqual(undone['style_pack'], 'studio-wall-depth')

    def test_patch_beat_surgical_update_conflict_tokens_and_locked_preservation(self):
        comp = self.client.call('/api/compile-spec', self._sample_spec_payload(dry_run=False))
        wid = comp['work_id']

        # Lock beat b2's layer manually to confirm patch_beat respects locked: true
        p = server.project(self.p['id'])
        b1_before = next(l for l in p['layers'] if l.get('sourceMacroId') == 'b1')
        b2_before = next(l for l in p['layers'] if l.get('sourceMacroId') == 'b2')
        b2_before['locked'] = True
        server.save(p)

        ctx = self.client.context(self.p['id'], [self.aid1])
        patch_payload = {
            'project_id': self.p['id'],
            'beat_id': 'b1',
            'changes': {'delay': 0.25, 'label': 'توفير حقيقي'},
            'work_id': wid,
            'memory_revision': ctx['memory_revision'],
            'base_fingerprint': ctx['base_fingerprint'],
            'asset_fingerprints': ctx['asset_fingerprints'],
        }

        # Reject stale/wrong conflict tokens
        for field, bad_val in [
            ('memory_revision', -1),
            ('base_fingerprint', 'stale'),
            ('work_id', 'ffffffffffff'),
            ('asset_fingerprints', {self.aid1: 'bad'}),
        ]:
            bad = copy.deepcopy(patch_payload)
            bad[field] = bad_val
            st, _, _ = self._raw_request('/api/patch-beat', bad)
            self.assertEqual(st, 400, f'patch-beat should reject bad {field}')

        # Apply surgical patch on b1
        patched = self.client.call('/api/patch-beat', patch_payload)
        self.assertTrue(patched['ok'])
        self.assertNotEqual(patched['edit_fingerprint'], ctx['base_fingerprint'])

        now = server.project(self.p['id'])
        b1_after = next(l for l in now['layers'] if l.get('sourceMacroId') == 'b1')
        b2_after = next(l for l in now['layers'] if l.get('sourceMacroId') == 'b2')
        self.assertAlmostEqual(b1_after['start'], b1_before['start'] + 0.25, places=2)
        self.assertEqual(b1_after['label'], 'توفير حقيقي')
        self.assertEqual(b2_after, b2_before)  # Unrelated locked beat untouched!

        # Replaying stale base_fingerprint fails
        with self.assertRaisesRegex(ValueError, 'تغيّرت'):
            self.client.call('/api/patch-beat', patch_payload)

    def test_hybrid_health_produce_real_export_preflight_sheet_and_csrf(self):
        health = self.client.call('/api/health')
        self.assertTrue(health['hybrid'])
        self.assertEqual(health['style_packs'], 12)
        self.assertEqual(health['builtin_style_packs'], 12)
        self.assertTrue(health['reference_gateway'])
        self.assertEqual(health['vision_ocr'], bool(vocr.is_available()))
        self.assertTrue(health['review_page'])
        self.assertTrue(health['export_qa'])
        self.assertTrue(health['style_extractor'])
        self.assertGreater(health['fonts'], 0)
        self.assertIn('vision_cutout', health)

        # render_settings accepts hybrid 4k/60 while keeping basic restricted
        self.assertEqual(rs.settings({'renderer': 'hybrid'}, {'resolution': '4k', 'fps': 60}), {'resolution': '4k', 'fps': 60})
        with self.assertRaises(ValueError):
            rs.settings({'renderer': 'basic'}, {'resolution': '4k', 'fps': 60})
        self.assertEqual(server.select_production_engine({'renderer': 'hybrid'}), 'hybrid')

        # Cross-origin CSRF rejected on new POST routes
        st, _, _ = self._raw_request('/api/preflight-sheet', {'project_id': self.p['id']}, headers={'Origin': 'http://evil.example'})
        self.assertEqual(st, 403)

        # Compile a real v2 spec
        comp = self.client.call('/api/compile-spec', self._sample_spec_payload(dry_run=False))
        wid = comp['work_id']

        # Preflight sheet <2-3s under <data_dir>/<pid>/works/<wid>/preflight.png
        sheet = self.client.call('/api/preflight-sheet', {'project_id': self.p['id'], 'work_id': wid}, timeout=60)
        self.assertTrue(sheet['ok'])
        expected_png = server.DATA / self.p['id'] / 'works' / wid / 'preflight.png'
        self.assertEqual(Path(sheet['path']), expected_png)
        self.assertTrue(expected_png.is_file())
        self.assertGreaterEqual(len(sheet['timestamps']), 1)
        self.assertLess(sheet['elapsed_ms'], 6000.0)

        # Serve generated preflight PNG safely via returned URL
        st, hdrs, png_bytes = self._raw_request(sheet['url'])
        self.assertEqual(st, 200)
        self.assertEqual(hdrs.get('Content-Type'), 'image/png')
        self.assertTrue(png_bytes.startswith(b'\x89PNG\r\n\x1a\n'))

        # Real hybrid export
        j = {}
        server.export(self.p['id'], j, renderer='hybrid')
        latest_exp = server.project(self.p['id'])['exports'][-1]
        self.assertEqual(latest_exp['engine'], 'hybrid')
        self.assertEqual((latest_exp['width'], latest_exp['height']), (1080, 1920))
        self.assertAlmostEqual(latest_exp['fps'], 30.0, delta=0.2)
        self.assertAlmostEqual(latest_exp['duration'], 2.0, delta=0.25)
        self.assertTrue(Path(latest_exp['path']).is_file())
        # Verify full BT.709 stream metadata (primaries + transfer + space) after grain/vignette
        ffp = server.command([
            server.FFPROBE, '-v', 'error', '-select_streams', 'v:0',
            '-show_entries', 'stream=color_space,color_primaries,color_transfer',
            '-of', 'json', latest_exp['path'],
        ])
        vmeta = json.loads(ffp.stdout)['streams'][0]
        self.assertEqual(vmeta.get('color_space'), 'bt709')
        self.assertEqual(vmeta.get('color_primaries'), 'bt709')
        self.assertEqual(vmeta.get('color_transfer'), 'bt709')
        # Source media strictly read-only
        self.assertEqual(hashlib.sha256(self.clip1.read_bytes()).hexdigest(), self.clip1_hash)
        self.assertEqual(hashlib.sha256(self.clip2.read_bytes()).hexdigest(), self.clip2_hash)

    def test_qa_card_parity_kicker_and_base_fingerprint_mirror(self):
        # Compile spec with kicker on editorial_callout + lower_third + stack_tags + paper_quote
        payload = self._sample_spec_payload(dry_run=False)
        payload['spec']['beats'] = [
            {'id': 'b_call', 'macro': 'editorial_callout', 'at': 0.1, 'duration': 0.6, 'kicker': 'نقطة مهمة', 'title': 'مونتاج سريع'},
            {'id': 'b_lt', 'macro': 'lower_third', 'at': 0.2, 'duration': 0.6, 'speaker_name': 'صادق عمار', 'role': 'مؤسس الاستوديو'},
            {'id': 'b_tags', 'macro': 'stack_tags', 'at': 0.8, 'duration': 0.6, 'tags': ['أول ميزة', 'ثاني ميزة', 'ثالث ميزة']},
            {'id': 'b_quote', 'macro': 'paper_quote', 'at': 1.2, 'duration': 0.7, 'quote': 'الإعلان الناجح يشبه الناس', 'attribution': 'صادق'},
        ]
        comp = self.client.call('/api/compile-spec', payload)
        self.assertTrue(comp['ok'])
        self.assertEqual(comp['base_fingerprint'], comp['edit_fingerprint'])

        layers = comp['work']['layers']
        callout = next(l for l in layers if l['type'] == 'calloutFrame')
        self.assertEqual(callout['kicker'], 'نقطة مهمة')
        self.assertEqual(callout['bidiKicker'], 'نقطة مهمة')

        # Surgical patch_beat also mirrors base_fingerprint == edit_fingerprint
        ctx = self.client.context(self.p['id'], [self.aid1])
        pb = self.client.call('/api/patch-beat', {
            'project_id': self.p['id'],
            'beat_id': 'b_call',
            'changes': {'kicker': 'تحديث سريع'},
            'work_id': comp['work_id'],
            'memory_revision': ctx['memory_revision'],
            'base_fingerprint': comp['base_fingerprint'],
            'asset_fingerprints': ctx['asset_fingerprints'],
        })
        self.assertTrue(pb['ok'])
        self.assertEqual(pb['base_fingerprint'], pb['edit_fingerprint'])
        callout_after = next(l for l in pb['work']['layers'] if l['type'] == 'calloutFrame')
        self.assertEqual(callout_after['kicker'], 'تحديث سريع')

        # Verify sprite_baker.cjs renders lowerThird speakerName, all stackTag items, paperQuote tone (no [object Object]), and callout kicker
        check_js = r"""
const fs = require('fs');
const src = fs.readFileSync('sprite_baker.cjs', 'utf8');
// Extract renderCardHtml / buildCardMarkup check via lightweight regex+eval of helper functions
const lower = JSON.parse(process.argv[1]);
const tags = JSON.parse(process.argv[2]);
const quote = JSON.parse(process.argv[3]);
const callout = JSON.parse(process.argv[4]);
// Load sprite_baker in a vm sandbox stopping before main()
const vm = require('vm');
const cutIdx = src.indexOf('async function main()');
const sandbox = { require, process, console, Buffer, URL, setTimeout, clearTimeout };
vm.runInNewContext(src.slice(0, cutIdx) + '\nthis.__renderCardHtml = renderCardHtml;', sandbox);
const lightTheme = { white: '#F5F2EC', black: '#101012', accent: '#E2A857' };
const hLower = sandbox.__renderCardHtml(lower, 1, 1080, lightTheme).html;
if (!hLower.includes('صادق عمار') || hLower.includes('تعريف ·')) throw new Error('lowerThird failed: ' + hLower);
const hTags = sandbox.__renderCardHtml(tags, 1, 1080, lightTheme).html;
for (const t of ['أول ميزة', 'ثاني ميزة', 'ثالث ميزة']) {
  if (!hTags.includes(t)) throw new Error('stackTag missing ' + t);
}
const hQuote = sandbox.__renderCardHtml(quote, 1, 1080, lightTheme).html;
if (hQuote.includes('[object Object]') || !hQuote.includes('#F4F0E8')) throw new Error('paperQuote bg failed: ' + hQuote);
const hCall = sandbox.__renderCardHtml(callout, 1, 1080, lightTheme).html;
if (!hCall.includes('تحديث سريع')) throw new Error('calloutFrame kicker missing: ' + hCall);
"""
        lt = next(l for l in pb['work']['layers'] if l['type'] == 'lowerThird')
        st_l = next(l for l in pb['work']['layers'] if l['type'] == 'stackTag')
        pq = next(l for l in pb['work']['layers'] if l['type'] == 'paperQuote')
        server.command([
            server.hf.node(), '-e', check_js,
            json.dumps(lt, ensure_ascii=False),
            json.dumps(st_l, ensure_ascii=False),
            json.dumps(pq, ensure_ascii=False),
            json.dumps(callout_after, ensure_ascii=False),
        ])

    def test_proxy_endpoint_and_range_seeking(self):
        st, hdrs, data = self._raw_request(f'/api/proxy/{self.p["id"]}/{self.aid1}?max_dim=720')
        self.assertEqual(st, 200)
        self.assertEqual(hdrs.get('Accept-Ranges'), 'bytes')
        self.assertGreater(len(data), 1024)
        proxies = list((server.DATA / '.render-cache' / 'proxies').glob('*.mp4'))
        self.assertTrue(proxies)

        # Range request returns HTTP 206 Partial Content
        st2, hdrs2, part = self._raw_request(
            f'/api/proxy/{self.p["id"]}/{self.aid1}?max_dim=720',
            headers={'Range': 'bytes=0-1023'},
        )
        self.assertEqual(st2, 206)
        self.assertEqual(len(part), 1024)
        self.assertTrue(hdrs2.get('Content-Range', '').startswith('bytes 0-1023/'))
        self.assertEqual(hashlib.sha256(self.clip1.read_bytes()).hexdigest(), self.clip1_hash)

    def test_vision_matte_endpoint(self):
        # Reject foreign asset
        st, _, _ = self._raw_request('/api/vision-matte', {'project_id': self.p['id'], 'asset_id': 'nonexistent'})
        self.assertEqual(st, 400)

        if vc.is_available():
            res = self.client.call('/api/vision-matte', {
                'project_id': self.p['id'],
                'asset_id': self.aid1,
                'start': 0.0,
                'end': 0.4,
                'width': 360,
                'height': 640,
                'fps': 15,
                'quality': 'balanced',
            }, timeout=120)
            self.assertTrue(res['ok'])
            self.assertTrue(Path(res['matte_path']).is_file())
            self.assertTrue(Path(res['matte_path']).resolve().is_relative_to((server.DATA / '.render-cache').resolve()))
            # Second call hits cache
            res2 = self.client.call('/api/vision-matte', {
                'project_id': self.p['id'],
                'asset_id': self.aid1,
                'start': 0.0,
                'end': 0.4,
                'width': 360,
                'height': 640,
                'fps': 15,
                'quality': 'balanced',
            }, timeout=60)
            self.assertTrue(res2['cached'])
        else:
            fake_matte = server.DATA / '.render-cache' / 'vision-mattes' / 'fake.mp4'
            fake_matte.parent.mkdir(parents=True, exist_ok=True)
            fake_matte.write_bytes(b'fake')
            with patch.object(vc, 'is_available', return_value=True), \
                 patch.object(vc, 'generate_alpha_matte', return_value={'matte_path': str(fake_matte), 'width': 360, 'height': 640, 'fps': 15, 'cached': False, 'duration_sec': 0.4}):
                res = self.client.call('/api/vision-matte', {'project_id': self.p['id'], 'asset_id': self.aid1, 'start': 0.0, 'end': 0.4})
                self.assertTrue(res['ok'])

    def test_search_media_across_filename_transcript_prosody_and_analysis(self):
        # 1. Transcript match with Arabic Alef normalization ("اعلان" matches "إعلان")
        r_tr = self.client.call(f'/api/search-media/{self.p["id"]}?q=%D8%A7%D8%B9%D9%84%D8%A7%D9%86')
        self.assertEqual(r_tr['matched'], 1)
        self.assertEqual(r_tr['results'][0]['asset_id'], self.aid1)
        self.assertIn('transcript', r_tr['results'][0]['matched_in'])
        self.assertTrue(r_tr['results'][0]['snippets'])

        # 2. Prosody summary match ("balanced_iraqi")
        r_pr = self.client.call(f'/api/search-media/{self.p["id"]}?q=balanced_iraqi')
        self.assertEqual(r_pr['matched'], 1)
        self.assertIn('prosody', r_pr['results'][0]['matched_in'])

        # 3. Visual analysis match ("خشبية" -> clip2)
        r_an = self.client.call(f'/api/search-media/{self.p["id"]}?q=%D8%AE%D8%B4%D8%A8%D9%8A%D8%A9')
        self.assertEqual(r_an['matched'], 1)
        self.assertEqual(r_an['results'][0]['asset_id'], self.aid2)
        self.assertIn('analysis', r_an['results'][0]['matched_in'])

        # 4. Filename match ("broll_product")
        r_fn = self.client.call(f'/api/search-media/{self.p["id"]}?q=broll_product')
        self.assertEqual(r_fn['matched'], 1)
        self.assertIn('filename', r_fn['results'][0]['matched_in'])

    def test_transcript_sidecar_offload_lazy_rehydrate_and_legacy_compat(self):
        proj_path = server.DATA / self.p['id'] / 'project.json'
        sidecar_path = server.DATA / self.p['id'] / 'videos' / self.aid1 / 'transcript_cache.json'

        # Big transcript (80 segments) saved via server.save()
        p = server.project(self.p['id'])
        big_segments = [
            {'start': i * 0.5, 'end': (i + 1) * 0.5, 'text': f'جملة رقم {i}', 'words': [{'start': i * 0.5, 'end': (i + 1) * 0.5, 'text': f'كلمة{i}'}]}
            for i in range(80)
        ]
        p['video_analyses'][self.aid1]['transcript'] = {
            'status': 'transcribed',
            'engine': 'test-asr',
            'reviewed': False,
            'language': 'ar',
            'duration': 40.0,
            'segments': big_segments,
            'uncertain': [],
            'speech_intervals': [[0.0, 40.0]],
        }
        server.save(p)

        # project.json on disk MUST hold only the tiny stub (no inline segments)
        raw_disk = json.loads(proj_path.read_text())
        disk_tr = raw_disk['video_analyses'][self.aid1]['transcript']
        self.assertNotIn('segments', disk_tr)
        self.assertEqual(disk_tr['segment_count'], 80)
        self.assertEqual(disk_tr['sidecar'], f'videos/{self.aid1}/transcript_cache.json')
        self.assertTrue(sidecar_path.is_file())
        self.assertEqual(len(json.loads(sidecar_path.read_text())['segments']), 80)

        # Re-saving reloaded project MUST NOT clobber transcript_cache.json with stub
        reloaded = server.project(self.p['id'])
        server.save(reloaded)
        self.assertEqual(len(json.loads(sidecar_path.read_text())['segments']), 80)

        # GET /api/video/<pid>/<aid> lazily re-hydrates full segments + speech_picks
        vid = self.client.call(f'/api/video/{self.p["id"]}/{self.aid1}')
        self.assertEqual(len(vid['record']['transcript']['segments']), 80)
        self.assertEqual(vid['speech_picks']['status'], 'transcribed')

        # Legacy inline project.json (no sidecar) still loads cleanly & migrates on next save
        sidecar_path.unlink()
        raw_disk['video_analyses'][self.aid1]['transcript'] = {
            'status': 'transcribed',
            'segments': [{'start': 0.0, 'end': 1.0, 'text': 'تفريغ قديم', 'words': [{'start': 0.0, 'end': 1.0, 'text': 'تفريغ'}]}],
            'uncertain': [],
        }
        server.write(proj_path, raw_disk)
        legacy_vid = self.client.call(f'/api/video/{self.p["id"]}/{self.aid1}')
        self.assertEqual(legacy_vid['record']['transcript']['segments'][0]['text'], 'تفريغ قديم')
        server.save(server.project(self.p['id']))
        self.assertTrue(sidecar_path.is_file())

    def test_speech_worker_prompt_and_data_dir_wiring(self):
        p = server.project(self.p['id'])
        prompt = server.build_asr_initial_prompt(p)
        self.assertIn('أكاديمية صادق', prompt)
        self.assertIn('Meta Ads', prompt)
        self.assertLessEqual(len(prompt), 220)

        a1 = next(a for a in p['assets'] if a['id'] == self.aid1)
        cmd, _ = server.build_asr_cmd(p, self.root / 'asr_out', a1)
        self.assertIn('speech_worker.py', cmd[1])
        self.assertIn('--data-dir', cmd)
        self.assertEqual(cmd[cmd.index('--data-dir') + 1], str(server.DATA))
        self.assertIn('--initial-prompt', cmd)
        self.assertEqual(cmd[cmd.index('--initial-prompt') + 1], prompt)

    def test_creation_wizard_style_pack_fast_deterministic_path(self):
        # Validate style_pack choices
        self.assertEqual(creation.settings({'style_pack': 'studio-wall-depth'})['style_pack'], 'studio-wall-depth')
        with self.assertRaises(ValueError):
            creation.settings({'style_pack': 'invalid-pack'})
        with self.assertRaises(ValueError):
            creation.settings({'renderer': 'invalid'})

        # Seed an initial work so we verify it remains untouched
        p = server.project(self.p['id'])
        p['timeline'] = [{'id': 'orig0001', 'asset': self.aid1, 'start': 0.0, 'end': 0.6, 'text': 'قديم', 'mute': False}]
        server.save(p)
        old_wid = server.project(self.p['id'])['active_work_id']
        old_snap = works.snapshot(server.DATA / self.p['id'], old_wid).read_bytes()

        # Run wizard with style_pack WITHOUT Codex CLI!
        p_now = server.project(self.p['id'])
        req = {
            'id': p_now['id'],
            'work_id': p_now['active_work_id'],
            'base_fingerprint': server.edit_fingerprint(p_now),
            'assets': [self.aid1],
            'request': 'اعرض فكرة تسريع المونتاج بحزمة عمق الجدار',
            'settings': {**creation.DEFAULTS, 'style_pack': 'studio-wall-depth', 'output': 'draft', 'captions': 'pairs'},
        }
        with patch.object(server, 'CODEX', None), \
             patch.object(server, 'ask_agent', side_effect=AssertionError('codex must not run for style_pack deterministic path')):
            spec = creation.prepare(p_now, req)
            self.assertEqual(spec['mode'], 'style_pack')
            self.assertEqual(spec['renderer'], 'hybrid')
            j = {}
            creation.run(p_now['id'], spec, j)

        self.assertEqual(j['stage'], 'done')
        after = server.project(self.p['id'])
        self.assertNotEqual(after['active_work_id'], old_wid)
        self.assertEqual(works.snapshot(server.DATA / self.p['id'], old_wid).read_bytes(), old_snap)
        self.assertEqual(after['style_pack'], 'studio-wall-depth')
        self.assertEqual(after['draft_origin'], 'studio_style_pack')
        self.assertTrue(after['caption_track']['phrases'])

    def test_workflow_cli_new_subcommands_and_wait_flag(self):
        # 1. style-packs & fonts
        packs_out = self._run_cli('style-packs', '--project', self.p['id'])
        self.assertEqual(packs_out['count'], 12)
        fonts_out = self._run_cli('fonts', '--arabic-only')
        self.assertGreater(fonts_out['count'], 0)

        # 2. search-media
        search_out = self._run_cli('search-media', '--project', self.p['id'], '--query', 'المونتاج')
        self.assertEqual(search_out['matched'], 1)
        self.assertEqual(search_out['results'][0]['asset_id'], self.aid1)

        # 3. validate-spec & compile-spec
        spec_file = self.root / 'spec.json'
        spec_file.write_text(json.dumps(self._sample_spec_payload(dry_run=False), ensure_ascii=False))
        val_out = self._run_cli('validate-spec', '--spec-file', str(spec_file))
        self.assertTrue(val_out['ok'])
        self.assertTrue(val_out['dry_run'])

        comp_out = self._run_cli('compile-spec', '--spec-file', str(spec_file))
        self.assertTrue(comp_out['ok'])
        self.assertTrue(comp_out['work_id'])

        # 4. patch-beat CLI
        pb_out = self._run_cli('patch-beat', '--project', self.p['id'], '--beat-id', 'b1', '--changes-json', '{"delay": 0.15}')
        self.assertTrue(pb_out['ok'])

        # 5. preflight-sheet CLI
        pf_out = self._run_cli('preflight-sheet', '--project', self.p['id'])
        self.assertTrue(pf_out['ok'])
        self.assertTrue(Path(pf_out['path']).is_file())

        # 6. export --renderer hybrid --wait polling
        exp_out = self._run_cli('export', '--project', self.p['id'], '--renderer', 'hybrid', '--wait', '--poll-interval', '0.1')
        self.assertTrue(exp_out['waited'])
        self.assertFalse(exp_out['running'])
        self.assertEqual(exp_out['latest_export']['engine'], 'hybrid')
        self.assertTrue(Path(exp_out['latest_export']['path']).is_file())

    def test_source_json_dependency_notices(self):
        src_doc = json.loads((server.ROOT / 'SOURCE.json').read_text())
        deps = src_doc['dependencies']
        self.assertIn('wav2vec2-large-xlsr-53-arabic', deps)
        self.assertIn('Apache-2.0', deps['wav2vec2-large-xlsr-53-arabic'])
        self.assertIn('wav2vec2-base-960h', deps)
        self.assertIn('Apache-2.0', deps['wav2vec2-base-960h'])
        self.assertIn('ctc-forced-aligner', deps)
        self.assertIn('BSD-2', deps['ctc-forced-aligner'])
        # Retained existing notices
        self.assertIn('remotion', deps)
        self.assertIn('hyperframes', deps)
        self.assertIn('motion_bank', src_doc)
        self.assertIn('voice_service', src_doc)
        # New Wave 1/2/3 notices
        self.assertIn('vision_cutout', src_doc)
        self.assertIn('hybrid_renderer', src_doc)
        self.assertEqual(len(sp.STYLE_PACK_IDS), 12)
        self.assertTrue(set(src_doc['style_packs']['packs']).issubset(set(sp.STYLE_PACK_IDS)))

    def test_data_dir_resolution_precedence_launch_local_and_server(self):
        cfg_file = self.root / 'runtime.json'
        rt_root = self.root / 'legacy_runtime'
        (rt_root / 'data').mkdir(parents=True)
        explicit_data = self.root / 'custom_data_dir'
        env_data = self.root / 'env_override_data'
        fake_app_root = self.root / 'app_root'

        # 1. runtime.json has both data_dir and runtime_root -> env SADEQ_DATA_DIR wins
        cfg_file.write_text(json.dumps({
            'runtime_root': str(rt_root),
            'data_dir': str(explicit_data),
        }))
        self.assertEqual(
            launch_local.resolve_data_dir(env={'SADEQ_DATA_DIR': str(env_data)}, config_path=cfg_file, root=fake_app_root),
            env_data,
        )
        self.assertEqual(
            server.resolve_data_dir(env={'SADEQ_DATA_DIR': str(env_data)}, config_path=cfg_file, root=fake_app_root),
            env_data,
        )

        # 2. No SADEQ_DATA_DIR -> runtime.json["data_dir"] wins over runtime_root/data and ROOT/data
        self.assertEqual(
            launch_local.resolve_data_dir(env={}, config_path=cfg_file, root=fake_app_root),
            explicit_data,
        )
        self.assertEqual(
            server.resolve_data_dir(env={}, config_path=cfg_file, root=fake_app_root),
            explicit_data,
        )
        env_built = launch_local.settings(env={}, config_path=cfg_file, root=fake_app_root)
        self.assertEqual(env_built['SADEQ_DATA_DIR'], str(explicit_data))

        # 3. Only runtime_root in runtime.json -> launch_local uses runtime_root/data; server falls back to ROOT/data
        cfg_file.write_text(json.dumps({'runtime_root': str(rt_root)}))
        self.assertEqual(
            launch_local.resolve_data_dir(env={}, config_path=cfg_file, root=fake_app_root),
            rt_root / 'data',
        )
        self.assertEqual(
            server.resolve_data_dir(env={}, config_path=cfg_file, root=fake_app_root),
            fake_app_root / 'data',
        )

        # 4. Missing runtime.json -> both fall back to ROOT/data
        cfg_file.unlink()
        self.assertEqual(
            launch_local.resolve_data_dir(env={}, config_path=cfg_file, root=fake_app_root),
            fake_app_root / 'data',
        )
        self.assertEqual(
            server.resolve_data_dir(env={}, config_path=cfg_file, root=fake_app_root),
            fake_app_root / 'data',
        )

    def test_review_page_static_and_full_notes_crud_lifecycle(self):
        comp = self.client.call('/api/compile-spec', self._sample_spec_payload(dry_run=False))
        wid = comp['work_id']
        self.assertEqual(comp['review_url'], f'/review/{self.p["id"]}/{wid}')

        # Export so review session has an actual MP4 version + automatic QA summary
        j = {}
        server.export(self.p['id'], j, renderer='hybrid')
        latest_exp = server.project(self.p['id'])['exports'][-1]
        self.assertEqual(latest_exp['review_url'], f'/review/{self.p["id"]}/{wid}')
        self.assertEqual(j['review_url'], f'/review/{self.p["id"]}/{wid}')
        self.assertIn('qa', latest_exp)
        self.assertTrue((Path(latest_exp['path']).parent / 'qa_report.json').is_file())

        # Static review routes
        for route, expected_mime, needle in [
            (f'/review/{self.p["id"]}/{wid}', 'text/html', b'review.js'),
            ('/review.html', 'text/html', b'review.css'),
            ('/review.js', 'javascript', b'SadeqReviewHelpers'),
            ('/review.css', 'text/css', b'--'),
        ]:
            st, hdrs, body = self._raw_request(route)
            self.assertEqual(st, 200, f'route {route} failed')
            self.assertIn(expected_mime, hdrs.get('Content-Type', ''))
            self.assertIn(needle, body)

        # GET /api/review/<pid>/<wid>
        rev_init = self.client.call(f'/api/review/{self.p["id"]}/{wid}')
        self.assertTrue(rev_init['ok'])
        self.assertEqual(rev_init['project_id'], self.p['id'])
        self.assertEqual(rev_init['project_name'], 'أكاديمية صادق')
        self.assertEqual(rev_init['work_id'], wid)
        self.assertEqual(rev_init['style_pack'], 'studio-wall-depth')
        self.assertEqual(rev_init['review_url'], f'/review/{self.p["id"]}/{wid}')
        self.assertEqual(len(rev_init['exports']), 1)
        self.assertEqual(rev_init['latest_export']['version'], latest_exp['version'])
        self.assertEqual(rev_init['latest_export']['renderer'], 'hybrid')
        self.assertIsNotNone(rev_init['latest_export']['qa'])
        self.assertEqual(rev_init['agent_brief']['open_count'], 0)

        # CSRF check on review POST
        st_csrf, _, _ = self._raw_request(
            f'/api/review/{self.p["id"]}/{wid}/note',
            {'t': 0.5, 'text': 'غير مصرح'},
            headers={'Origin': 'http://evil.example'},
        )
        self.assertEqual(st_csrf, 403)

        # POST /note with pin & range & export_version -> context auto-resolved
        added = self.client.call(f'/api/review/{self.p["id"]}/{wid}/note', {
            't': 0.6,
            'end_t': 1.2,
            'x': 42.5,
            'y': 31.0,
            'category': 'card',
            'text': 'كبّر بطاقة 80% شوية هنا',
            'export_version': latest_exp['version'],
        })
        self.assertTrue(added['ok'])
        nid = added['note']['id']
        self.assertEqual(added['note']['category'], 'card')
        self.assertEqual(added['note']['context']['clip_id'], 'c1')
        self.assertTrue(any(b['id'] == 'b1' for b in added['note']['context']['active_beats']))
        self.assertEqual(added['agent_brief']['open_count'], 1)
        self.assertIn('كبّر بطاقة 80% شوية هنا', added['agent_brief']['prompt_ar'])

        # Project payload reports open_review_notes & review_url
        proj_view = self.client.call(f'/api/project/{self.p["id"]}')['project']
        self.assertEqual(proj_view['review_url'], f'/review/{self.p["id"]}/{wid}')
        self.assertEqual(proj_view['open_review_notes'], 1)
        w_row = next(w for w in proj_view['work_list'] if w['id'] == wid)
        self.assertEqual(w_row['open_review_notes'], 1)
        self.assertEqual(w_row['review_url'], f'/review/{self.p["id"]}/{wid}')

        # POST /resolve -> marks resolved
        resolved = self.client.call(f'/api/review/{self.p["id"]}/{wid}/resolve', {
            'note_ids': [nid],
            'resolution': 'تم تكبير البطاقة 15%',
        })
        self.assertTrue(resolved['ok'])
        self.assertEqual(resolved['agent_brief']['open_count'], 0)
        self.assertEqual(resolved['review']['notes'][0]['status'], 'resolved')
        self.assertEqual(resolved['review']['notes'][0]['resolution'], 'تم تكبير البطاقة 15%')

        # POST /resolve with reopen=True -> re-opens cleanly
        reopened = self.client.call(f'/api/review/{self.p["id"]}/{wid}/resolve', {
            'note_ids': [nid],
            'resolution': '',
            'reopen': True,
            'status': 'open',
        })
        self.assertTrue(reopened['ok'])
        self.assertEqual(reopened['agent_brief']['open_count'], 1)
        self.assertEqual(reopened['review']['notes'][0]['status'], 'open')

        # POST /approve -> approve & un-approve
        app_on = self.client.call(f'/api/review/{self.p["id"]}/{wid}/approve', {
            'approved': True,
            'export_version': latest_exp['version'],
        })
        self.assertTrue(app_on['ok'])
        self.assertTrue(app_on['review']['approved'])
        self.assertEqual(app_on['review']['approved_export'], latest_exp['version'])

        app_off = self.client.call(f'/api/review/{self.p["id"]}/{wid}/approve', {'approved': False})
        self.assertTrue(app_off['ok'])
        self.assertFalse(app_off['review']['approved'])

        # POST /delete -> deletes note
        deleted = self.client.call(f'/api/review/{self.p["id"]}/{wid}/delete', {'note_id': nid})
        self.assertTrue(deleted['ok'])
        self.assertEqual(deleted['review']['notes'], [])
        self.assertEqual(deleted['agent_brief']['total_count'], 0)

    def test_extract_style_custom_pack_compile_creation_and_delete_protection(self):
        # 1. Extract via project_id + asset_id
        ext1 = self.client.call('/api/extract-style', {
            'project_id': self.p['id'],
            'asset_id': self.aid1,
            'name': 'ستايل بغداد التحريري',
            'pack_id': 'baghdad-editorial',
            'respect_brand_memory': True,
        }, timeout=120)
        self.assertTrue(ext1['ok'])
        pack1_id = ext1['pack']['id']
        self.assertTrue(pack1_id.startswith('custom-'))
        self.assertTrue(Path(ext1['contact_sheet_path']).is_file())
        self.assertEqual(ext1['contact_sheet_url'], f'/style-extract/{pack1_id}/contact_sheet.png')
        self.assertIn('pacing_profile', ext1['metrics'])

        # Serve contact sheet PNG safely & reject path traversal
        st_ok, hdrs_ok, png_raw = self._raw_request(ext1['contact_sheet_url'])
        self.assertEqual(st_ok, 200)
        self.assertEqual(hdrs_ok.get('Content-Type'), 'image/png')
        self.assertTrue(png_raw.startswith(b'\x89PNG\r\n\x1a\n'))
        st_bad, _, _ = self._raw_request('/style-extract/..%2F..%2Fetc/contact_sheet.png')
        self.assertIn(st_bad, (400, 404))

        # 2. /api/style-packs & /api/health now include the custom pack (12 + 1 = 13)
        packs_list = self.client.call(f'/api/style-packs?project={self.p["id"]}')
        self.assertEqual(packs_list['count'], 13)
        custom_entry = next(pk for pk in packs_list['style_packs'] if pk['id'] == pack1_id)
        self.assertTrue(custom_entry['custom'])
        self.assertEqual(custom_entry['contact_sheet_url'], ext1['contact_sheet_url'])
        self.assertEqual(custom_entry['palette']['brand_primary'], '#112233')
        self.assertEqual(self.client.call('/api/health')['style_packs'], 13)

        # 3. Compile spec, patch beat, and creation.py all work with custom pack!
        custom_spec = self._sample_spec_payload(dry_run=False)
        custom_spec['spec']['style_pack'] = pack1_id
        comp = self.client.call('/api/compile-spec', custom_spec)
        self.assertTrue(comp['ok'])
        self.assertEqual(comp['work']['style_pack'], pack1_id)

        ctx = self.client.context(self.p['id'], [self.aid1])
        pb = self.client.call('/api/patch-beat', {
            'project_id': self.p['id'],
            'beat_id': 'b1',
            'changes': {'label': 'تحديث مخصص'},
            'work_id': comp['work_id'],
            'memory_revision': ctx['memory_revision'],
            'base_fingerprint': ctx['base_fingerprint'],
            'asset_fingerprints': ctx['asset_fingerprints'],
        })
        self.assertTrue(pb['ok'])
        self.assertEqual(creation.settings({'style_pack': pack1_id}, data_dir=server.DATA)['style_pack'], pack1_id)

        # 4. Extract second pack via mocked public URL
        with patch.object(sx, 'download_public_reference', return_value={'path': str(self.clip2), 'url': 'https://example.com/ref.mp4', 'downloads_dir': str(server.DATA), 'size_bytes': self.clip2.stat().st_size}) as mock_dl:
            ext2 = self.client.call('/api/extract-style', {
                'url': 'https://example.com/ref.mp4',
                'name': 'Public Ref Pack',
                'pack_id': 'public-ref-test',
            }, timeout=120)
            mock_dl.assert_called_once()
        self.assertTrue(ext2['ok'])
        pack2_id = ext2['pack']['id']

        # 5. Built-in packs CANNOT be deleted via POST or DELETE
        st_bi_post, _, _ = self._raw_request('/api/style-packs/delete', {'pack_id': 'studio-wall-depth'})
        self.assertEqual(st_bi_post, 400)
        st_bi_del, _, _ = self._raw_request('/api/style-packs/studio-wall-depth', method='DELETE')
        self.assertEqual(st_bi_del, 400)

        # CSRF check on DELETE
        st_del_csrf, _, _ = self._raw_request(f'/api/style-packs/{pack1_id}', headers={'Origin': 'http://evil.example'}, method='DELETE')
        self.assertEqual(st_del_csrf, 403)

        # Delete custom pack 1 via DELETE and custom pack 2 via POST /api/style-packs/delete
        del1 = self.client.call(f'/api/style-packs/{pack1_id}', method='DELETE')
        self.assertTrue(del1['ok'])
        self.assertTrue(del1['deleted'])
        del2 = self.client.call('/api/style-packs/delete', {'pack_id': pack2_id})
        self.assertTrue(del2['ok'])
        self.assertTrue(del2['deleted'])
        # Second delete returns 404
        st_missing, _, _ = self._raw_request('/api/style-packs/delete', {'pack_id': pack2_id})
        self.assertEqual(st_missing, 404)
        self.assertEqual(self.client.call('/api/health')['style_packs'], 12)

    def test_export_qa_audit_transcript_and_head_box_wiring(self):
        comp = self.client.call('/api/compile-spec', self._sample_spec_payload(dry_run=False))
        wid = comp['work_id']
        j = {}
        server.export(self.p['id'], j, renderer='hybrid')
        latest_exp = server.project(self.p['id'])['exports'][-1]
        self.assertIn('qa', latest_exp)
        for k in ('status', 'passed', 'warnings_count', 'failures_count', 'summary_ar'):
            self.assertIn(k, latest_exp['qa'])

        # 1. POST /api/export-qa by project_id + work_id
        qa_res = self.client.call('/api/export-qa', {'project_id': self.p['id'], 'work_id': wid}, timeout=120)
        self.assertTrue(qa_res['ok'])
        self.assertIn(qa_res['qa']['status'], ('pass', 'warn', 'fail'))
        check_names = {c['name'] for c in qa_res['qa']['checks']}
        self.assertEqual(check_names, {'stream_metadata', 'black_frames', 'frozen_frames', 'audio_loudness', 'color_fidelity'})
        self.assertTrue(Path(qa_res['qa_report_path']).is_file())

        # 2. POST /api/export-qa by mp4_path inside DATA works; outside DATA rejected (403)
        qa_by_path = self.client.call('/api/export-qa', {'mp4_path': latest_exp['path']}, timeout=120)
        self.assertTrue(qa_by_path['ok'])
        st_out, _, _ = self._raw_request('/api/export-qa', {'mp4_path': str(self.clip1)})
        self.assertEqual(st_out, 403)

        # 3. POST /api/audit-transcript on clean sidecar transcript -> pass
        clean_audit = self.client.call('/api/audit-transcript', {'project_id': self.p['id'], 'asset_id': self.aid1})
        self.assertTrue(clean_audit['ok'])
        self.assertEqual(clean_audit['audit']['status'], 'pass')

        # 4. POST /api/audit-transcript on hallucinated sidecar transcript -> fail
        p = server.project(self.p['id'])
        p['video_analyses'][self.aid1]['transcript'] = {
            'status': 'transcribed',
            'duration': 6.0,
            'segments': [
                {'start': 0.0, 'end': 2.0, 'text': 'اشتركوا في القناة شكرا للمشاهدة', 'words': []},
                {'start': 2.1, 'end': 4.5, 'text': 'هذا ممتاز هذا ممتاز هذا ممتاز هذا ممتاز', 'words': []},
            ],
        }
        server.save(p)  # offloads to sidecar transcript_cache.json
        bad_audit = self.client.call('/api/audit-transcript', {'project_id': self.p['id'], 'asset_id': self.aid1})
        self.assertTrue(bad_audit['ok'])
        self.assertEqual(bad_audit['audit']['status'], 'fail')
        issue_types = {i['type'] for i in bad_audit['audit']['issues']}
        self.assertIn('hallucination_boilerplate', issue_types)
        self.assertIn('repetition_loop', issue_types)

        # 5. Vision head-box wiring for behind-subject depthTitle requesting headGap
        ws = {'layers': [{'type': 'depthTitle', 'zPlane': 'behind_subject', 'headGap': True, 'enabled': True}]}
        self.assertTrue(server._needs_head_box(ws))
        fake_hb = {'detected': True, 'cx': 0.5, 'cy': 0.3, 'width': 0.2, 'height': 0.25, 'left_x': 0.4, 'right_x': 0.6, 'top_y': 0.18, 'bottom_y': 0.43}
        with patch.object(vc, 'is_available', return_value=True), \
             patch.object(vc, 'generate_alpha_matte', return_value={'matte_path': '/tmp/m.mp4'}), \
             patch.object(vc, 'detect_head_box', return_value=fake_hb) as mock_hb:
            adapted = server._vision_matte_adapter({'src_path': str(self.clip1), 'start': 0.0, 'end': 1.0, 'data_dir': str(server.DATA)}, want_head_box=True)
            mock_hb.assert_called_once()
            self.assertEqual(adapted['matte_path'], '/tmp/m.mp4')
            self.assertEqual(adapted['head_box'], fake_hb)

    def test_workflow_cli_wave3_subcommands(self):
        comp = self.client.call('/api/compile-spec', self._sample_spec_payload(dry_run=False))
        wid = comp['work_id']
        j = {}
        server.export(self.p['id'], j, renderer='hybrid')

        # 1. review-url
        r_url = self._run_cli('review-url', '--project', self.p['id'], '--work', wid)
        self.assertTrue(r_url['ok'])
        self.assertEqual(r_url['review_url'], f'{self.base}/review/{self.p["id"]}/{wid}')

        # Add a note via API then inspect & resolve via workflow CLI
        note_res = self.client.call(f'/api/review/{self.p["id"]}/{wid}/note', {
            't': 0.5, 'category': 'caption', 'text': 'عدّل الكلمة الأولى',
        })
        nid = note_res['note']['id']

        # 2. review-notes
        r_notes = self._run_cli('review-notes', '--project', self.p['id'], '--status', 'open')
        self.assertTrue(r_notes['ok'])
        self.assertEqual(len(r_notes['notes']), 1)
        self.assertEqual(r_notes['notes'][0]['id'], nid)

        # 3. resolve-notes
        r_res = self._run_cli('resolve-notes', '--project', self.p['id'], '--note-ids', nid, '--resolution', 'تم تعديل الكلمة')
        self.assertTrue(r_res['ok'])
        self.assertEqual(r_res['agent_brief']['open_count'], 0)

        # 4. extract-style
        r_ext = self._run_cli('extract-style', '--project', self.p['id'], '--asset', self.aid1, '--name', 'CLI Extracted Style', '--pack-id', 'cli-extracted')
        self.assertTrue(r_ext['ok'])
        self.assertTrue(r_ext['pack']['id'].startswith('custom-'))

        # 5. export-qa
        r_qa = self._run_cli('export-qa', '--project', self.p['id'], '--work', wid)
        self.assertTrue(r_qa['ok'])
        self.assertIn('checks', r_qa['qa'])

        # 6. audit-transcript
        r_aud = self._run_cli('audit-transcript', '--project', self.p['id'], '--asset', self.aid1)
        self.assertTrue(r_aud['ok'])
        self.assertEqual(r_aud['audit']['status'], 'pass')

    def test_reference_gateway_analyze_history_media_and_apply_lifecycle(self):
        # 1. Cross-origin CSRF rejected on both gateway POST routes
        for route, body in [
            ('/api/reference-gateway/analyze', {'video_path': str(self.clip1)}),
            ('/api/reference-gateway/apply', {'project_id': self.p['id'], 'style_pack': 'realestate-speedramp', 'asset_ids': [self.aid1]}),
        ]:
            st_csrf, _, _ = self._raw_request(route, body, headers={'Origin': 'http://evil.example'})
            self.assertEqual(st_csrf, 403, f'CSRF should reject {route}')

        # 2. Analyze local video via POST /api/reference-gateway/analyze
        analyzed = self.client.call('/api/reference-gateway/analyze', {
            'video_path': str(self.clip1),
            'name': 'مرجع بغداد العقاري',
            'pack_id': 'baghdad-ref-gw',
            'run_ocr': True,
            'run_audio_dsp': True,
            'run_asr': False,
            'save_style_pack': True,
            'respect_brand_memory': True,
        }, timeout=120)
        self.assertTrue(analyzed['ok'])
        ref_id = analyzed['ref_id']
        self.assertEqual(analyzed['title'], 'مرجع بغداد العقاري')
        self.assertEqual(analyzed['source_type'], 'local')
        self.assertIsInstance(analyzed['elapsed_ms'], (int, float))
        self.assertEqual(analyzed['hook_strip_url'], f'/ref-gateway/{ref_id}/hook_strip.png')
        self.assertEqual(analyzed['contact_sheet_url'], f'/ref-gateway/{ref_id}/contact_sheet.png')
        self.assertEqual(analyzed['visuals']['hook_strip_url'], analyzed['hook_strip_url'])
        self.assertEqual(analyzed['visuals']['contact_sheet_url'], analyzed['contact_sheet_url'])
        self.assertTrue(Path(analyzed['hook_strip_path']).resolve().is_relative_to((server.DATA / '.render-cache' / 'reference-gateway').resolve()))
        self.assertTrue(Path(analyzed['contact_sheet_path']).resolve().is_relative_to((server.DATA / '.render-cache' / 'reference-gateway').resolve()))
        self.assertEqual(analyzed['saved_pack']['origin'], 'reference_gateway')
        self.assertIn('clone_blueprint', analyzed)
        self.assertIn('summary_ar', analyzed)
        # Source media strictly read-only
        self.assertEqual(hashlib.sha256(self.clip1.read_bytes()).hexdigest(), self.clip1_hash)

        # 3. Serve hook_strip.png & contact_sheet.png safely via /ref-gateway/<ref_id>/<file>
        for url in (analyzed['hook_strip_url'], analyzed['contact_sheet_url']):
            st_img, hdrs_img, png_bytes = self._raw_request(url)
            self.assertEqual(st_img, 200)
            self.assertEqual(hdrs_img.get('Content-Type'), 'image/png')
            self.assertTrue(png_bytes.startswith(b'\x89PNG\r\n\x1a\n'))

        # Strict path-traversal & allowlist rejection on /ref-gateway/
        for bad_url, allowed_codes in [
            ('/ref-gateway/..%2F..%2Fetc/hook_strip.png', (400, 403)),
            ('/ref-gateway/../hook_strip.png', (400, 403)),
            (f'/ref-gateway/{ref_id}/analysis.json', (403,)),
            (f'/ref-gateway/{ref_id}/source_ref.mp4', (403,)),
            ('/ref-gateway/nonexistent_ref_404/hook_strip.png', (404,)),
        ]:
            st_bad, _, _ = self._raw_request(bad_url)
            self.assertIn(st_bad, allowed_codes, f'unexpected status {st_bad} for {bad_url}')

        # Symlink escape inside reference-gateway cache rejected
        escape_dir = rg.gateway_cache_dir(server.DATA) / 'symlink_escape'
        escape_dir.mkdir(parents=True, exist_ok=True)
        outside_file = self.root / 'secret.png'
        outside_file.write_bytes(b'\x89PNG\r\n\x1a\nsecret')
        (escape_dir / 'hook_strip.png').symlink_to(outside_file)
        st_sym, _, _ = self._raw_request('/ref-gateway/symlink_escape/hook_strip.png')
        self.assertEqual(st_sym, 403)

        # 4. /api/style-packs exposes gateway custom pack with working /ref-gateway/ preview URLs & brand colors
        packs_proj = self.client.call(f'/api/style-packs?project={self.p["id"]}')
        gw_pack = next(pk for pk in packs_proj['style_packs'] if pk['id'] == analyzed['saved_pack']['id'])
        self.assertEqual(gw_pack['contact_sheet_url'], analyzed['contact_sheet_url'])
        self.assertEqual(gw_pack['hook_strip_url'], analyzed['hook_strip_url'])
        self.assertEqual(gw_pack['palette']['brand_primary'], '#112233')
        self.assertEqual(gw_pack['palette']['primary_accent'], '#FF6600')

        # 5. GET /api/reference-gateway/history & detail route
        hist = self.client.call('/api/reference-gateway/history')
        self.assertTrue(hist['ok'])
        self.assertEqual(hist['count'], 1)
        self.assertEqual(len(hist['items']), 1)
        self.assertEqual(hist['items'][0]['ref_id'], ref_id)
        self.assertEqual(hist['items'][0]['hook_strip_url'], analyzed['hook_strip_url'])
        self.assertEqual(hist['items'][0]['contact_sheet_url'], analyzed['contact_sheet_url'])

        detail = self.client.call(f'/api/reference-gateway/history/{ref_id}')
        self.assertTrue(detail['ok'])
        self.assertEqual(detail['ref_id'], ref_id)
        self.assertEqual(detail['hook_strip_url'], analyzed['hook_strip_url'])

        # 6. Analyze via project_id + asset_id, plus ReferenceSourceError handling on gated URL
        by_asset = self.client.call('/api/reference-gateway/analyze', {
            'project_id': self.p['id'],
            'asset_id': self.aid2,
            'run_ocr': False,
            'run_audio_dsp': True,
            'run_asr': False,
            'save_style_pack': False,
        }, timeout=120)
        self.assertTrue(by_asset['ok'])
        self.assertIsNone(by_asset['saved_pack'])

        with patch.object(
            rg,
            'analyze_reference',
            side_effect=rg.ReferenceSourceError('gated_url', 'رابط محمي', 'Gated URL rejected'),
        ):
            st_gated, _, raw_gated = self._raw_request('/api/reference-gateway/analyze', {'url': 'https://example.com/private.mp4'})
            self.assertEqual(st_gated, 400)
            gated_json = json.loads(raw_gated)
            self.assertFalse(gated_json['ok'])
            self.assertEqual(gated_json['code'], 'gated_url')

        # 7. POST /api/reference-gateway/apply — enforce ALL 4 conflict tokens!
        ctx = self.client.context(self.p['id'], [self.aid1, self.aid2])
        apply_payload = {
            'project_id': self.p['id'],
            'ref_id': ref_id,
            'asset_ids': [self.aid1, self.aid2],
            'work_id': ctx['active_work_id'],
            'memory_revision': ctx['memory_revision'],
            'base_fingerprint': ctx['base_fingerprint'],
            'asset_fingerprints': ctx['asset_fingerprints'],
            'aspect': '9:16',
            'custom_headline': 'عنوان مشروعي الحقيقي',
            'custom_kicker': 'عرض حصري',
        }
        for field, bad_val in [
            ('memory_revision', 999),
            ('base_fingerprint', 'stale-ref-fp'),
            ('work_id', 'bbbbbbbbbbbb'),
            ('asset_fingerprints', {self.aid1: 'bad-sha', self.aid2: ctx['asset_fingerprints'][self.aid2]}),
        ]:
            bad_req = copy.deepcopy(apply_payload)
            bad_req[field] = bad_val
            st_bad_tok, _, body_bad_tok = self._raw_request('/api/reference-gateway/apply', bad_req)
            self.assertEqual(st_bad_tok, 409, f'apply should reject stale {field} with 409')
            self.assertFalse(json.loads(body_bad_tok)['ok'])

        for missing_field in ('memory_revision', 'base_fingerprint', 'asset_fingerprints'):
            miss_req = copy.deepcopy(apply_payload)
            miss_req.pop(missing_field)
            st_miss, _, _ = self._raw_request('/api/reference-gateway/apply', miss_req)
            self.assertEqual(st_miss, 400, f'apply should reject missing {missing_field}')

        # Busy job guard
        server.JOBS[self.p['id']] = {'running': True}
        with self.assertRaisesRegex(ValueError, 'الحالية'):
            self.client.call('/api/reference-gateway/apply', apply_payload)
        server.JOBS.pop(self.p['id'])

        # 8. Valid apply hydrates sidecar transcripts, persists editable Timeline v2, mirrors fingerprints
        applied = self.client.call('/api/reference-gateway/apply', apply_payload)
        self.assertTrue(applied['ok'])
        self.assertEqual(applied['errors'], [])
        self.assertGreaterEqual(applied['compiled_ms'], 0.0)
        self.assertEqual(applied['edit_fingerprint'], applied['base_fingerprint'])
        self.assertEqual(applied['style_pack'], analyzed['saved_pack']['id'])
        wid1 = applied['work_id']
        self.assertEqual(applied['review_url'], f'/review/{self.p["id"]}/{wid1}')
        self.assertFalse(applied['grounding']['reference_speech_copied'])
        self.assertFalse(applied['grounding']['reference_footage_copied'])
        self.assertTrue(applied['grounding']['captions_grounded_in_user_transcript'])
        self.assertTrue(applied['work']['caption_track']['phrases'])
        caption_joined = ' '.join(p['text'] for p in applied['work']['caption_track']['phrases'])
        self.assertIn('80%', caption_joined)

        saved_after = server.project(self.p['id'])
        self.assertEqual(saved_after['active_work_id'], wid1)
        self.assertEqual(saved_after['style_pack'], analyzed['saved_pack']['id'])
        self.assertEqual(saved_after['draft_origin'], 'reference_gateway')
        self.assertTrue(saved_after['timeline'])

        # 9. Add a manual locked: true layer, then re-apply via style_pack only -> locked layer survives!
        manual_locked = {
            'id': 'reflock99001',
            'type': 'text',
            'name': 'طبقة محمية',
            'text': 'ملاحظة يدوية ثابتة',
            'start': 0.0,
            'end': 1.2,
            'x': 20.0,
            'y': 18.0,
            'width': 40.0,
            'font': 'Alexandria',
            'fontSize': 46.0,
            'color': '#FFFFFF',
            'locked': True,
            'enabled': True,
        }
        saved_after['layers'].append(manual_locked)
        server.save(saved_after)

        ctx2 = self.client.context(self.p['id'], [self.aid1])
        re_applied = self.client.call('/api/reference-gateway/apply', {
            'project_id': self.p['id'],
            'style_pack': 'luxury-serif-authority',
            'asset_ids': [self.aid1],
            'work_id': wid1,
            'memory_revision': ctx2['memory_revision'],
            'base_fingerprint': ctx2['base_fingerprint'],
            'asset_fingerprints': ctx2['asset_fingerprints'],
            'aspect': '9:16',
            'custom_headline': 'سلطة فاخرة',
        })
        self.assertTrue(re_applied['ok'])
        self.assertEqual(re_applied['work_id'], wid1)
        self.assertEqual(re_applied['style_pack'], 'luxury-serif-authority')
        self.assertEqual(re_applied['edit_fingerprint'], re_applied['base_fingerprint'])
        final_p = server.project(self.p['id'])
        self.assertEqual(final_p['style_pack'], 'luxury-serif-authority')
        locked_hits = [l for l in final_p['layers'] if l.get('id') == 'reflock99001']
        self.assertEqual(len(locked_hits), 1)
        self.assertTrue(locked_hits[0]['locked'])
        self.assertEqual(locked_hits[0]['text'], 'ملاحظة يدوية ثابتة')

    def test_workflow_cli_reference_gateway_commands(self):
        # 1. workflow.py analyze-link <local_path> --name ... --no-asr --no-ocr
        al_out = self._run_cli(
            'analyze-link', str(self.clip1),
            '--name', 'CLI Ref Style',
            '--no-asr', '--no-ocr',
        )
        self.assertTrue(al_out['ok'])
        ref_id = al_out['ref_id']
        self.assertEqual(al_out['hook_strip_url'], f'/ref-gateway/{ref_id}/hook_strip.png')
        self.assertEqual(al_out['contact_sheet_url'], f'/ref-gateway/{ref_id}/contact_sheet.png')
        self.assertIsNotNone(al_out['saved_pack'])

        # 2. workflow.py analyze-link --project <pid> --asset <aid> --no-save-pack
        al_asset = self._run_cli(
            'analyze-link',
            '--project', self.p['id'],
            '--asset', self.aid2,
            '--no-asr', '--no-ocr', '--no-save-pack',
        )
        self.assertTrue(al_asset['ok'])
        self.assertIsNone(al_asset['saved_pack'])

        # 3. workflow.py apply-reference --project <pid> --ref <ref_id> --asset <aid1> --asset <aid2> ...
        ar_out = self._run_cli(
            'apply-reference',
            '--project', self.p['id'],
            '--ref', ref_id,
            '--asset', self.aid1,
            '--asset', self.aid2,
            '--headline', 'عنوان من الطرفية',
            '--kicker', 'اختبار سريع',
            '--aspect', '9:16',
        )
        self.assertTrue(ar_out['ok'])
        self.assertEqual(ar_out['edit_fingerprint'], ar_out['base_fingerprint'])
        self.assertEqual(ar_out['review_url'], f'/review/{self.p["id"]}/{ar_out["work_id"]}')
        self.assertTrue(ar_out['work']['timeline'])

        # 4. workflow.py apply-reference with --render --wait exports real hybrid MP4
        ar_render = self._run_cli(
            'apply-reference',
            '--project', self.p['id'],
            '--ref', ref_id,
            '--asset', self.aid1,
            '--aspect', '9:16',
            '--render', '--wait',
            '--poll-interval', '0.1',
        )
        self.assertTrue(ar_render['waited'])
        self.assertTrue(ar_render['applied']['ok'])
        self.assertEqual(ar_render['latest_export']['engine'], 'hybrid')
        self.assertTrue(Path(ar_render['latest_export']['path']).is_file())


if __name__ == '__main__':
    unittest.main()
