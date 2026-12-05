"""Boundary tests for Wave 1 / P0 core bug fixes, HDR->SDR, Remotion bundle cache, and server hygiene."""
import copy, hashlib, json, os, subprocess, tempfile, threading, time, unittest, urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

import hyperframes_bridge as hf
import project_memory as pm
import remotion_bridge as rm
import render_runtime as rr
import server
import video_works as works
import workflow


class RotationAndHDRTests(unittest.TestCase):
    def test_rotated_portrait_probe_and_full_1080x1920_preservation(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            base = root / 'coded_landscape.mp4'
            rotated = root / 'iphone_portrait.mp4'
            scaled = root / 'prepared.mp4'
            server.command([
                server.FFMPEG, '-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=s=1920x1080:r=30:d=0.3',
                '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-y', str(base)
            ])
            server.command([
                server.FFMPEG, '-v', 'error', '-display_rotation:v:0', '-90',
                '-i', str(base), '-c', 'copy', '-y', str(rotated)
            ])

            meta = server.probe(rotated)
            self.assertEqual((meta['width'], meta['height']), (1080, 1920))
            self.assertEqual((meta['coded_width'], meta['coded_height']), (1920, 1080))
            self.assertEqual(abs(meta['rotation']) % 180, 90)

            # Verify tags.rotate fallback and no double-swapping on already-normalized meta
            self.assertEqual(rr.stream_rotation({'tags': {'rotate': '90'}}), 90)
            self.assertEqual(rr.stream_rotation({'tags': {'rotate': '270'}}), 270)
            self.assertEqual(rr.stream_rotation({'side_data_list': [{'rotation': -90}]}), -90)
            self.assertEqual(rr.display_dimensions(meta), (1080, 1920))
            self.assertEqual(rr.display_dimensions({'width': 1920, 'height': 1080, 'rotation': -90}), (1080, 1920))
            self.assertEqual(rr.display_dimensions({'width': 1920, 'height': 1080, 'rotation': 180}), (1920, 1080))

            vf = rr.clip_filter(meta, 1080, 1920, 30)
            self.assertIn('scale=1080:1920:', vf)
            self.assertNotIn('scale=1080:1080:', vf)

            # Run real FFmpeg prep and confirm full 1080x1920 output (not downscaled 608x1080)
            server.command([
                server.FFMPEG, '-v', 'error', '-i', str(rotated), '-vf', vf,
                '-c:v', 'libx264', '-preset', 'fast', '-pix_fmt', 'yuv420p', '-y', str(scaled)
            ])
            out_meta = server.probe(scaled)
            self.assertEqual((out_meta['width'], out_meta['height']), (1080, 1920))

    def test_hdr_to_sdr_tonemap_hlg_and_pq_and_no_hard_rejection(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            src_dir = root / 'source'
            src_dir.mkdir()
            old_data = server.DATA
            server.DATA = root / 'data'
            try:
                for name, trc in [('hlg', 'arib-std-b67'), ('pq', 'smpte2084')]:
                    clip = src_dir / f'{name}.mp4'
                    server.command([
                        server.FFMPEG, '-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=s=320x180:r=30:d=0.4',
                        '-vf', f'format=yuv420p10le,setparams=color_primaries=bt2020:color_trc={trc}:colorspace=bt2020nc',
                        '-c:v', 'libx264', '-pix_fmt', 'yuv420p10le',
                        '-color_primaries', 'bt2020', '-color_trc', trc, '-colorspace', 'bt2020nc',
                        '-y', str(clip)
                    ])
                    meta = server.probe(clip)
                    self.assertTrue(meta['hdr'], name)
                    vf = rr.clip_filter(meta, 1920, 1080, 30, pad_tail=True)
                    self.assertIn('tonemap=hable', vf)
                    self.assertIn('colorspace=all=bt709', vf)
                    self.assertNotIn('zscale', vf)

                    sdr_out = root / f'{name}_sdr.mp4'
                    server.command([
                        server.FFMPEG, '-v', 'error', '-i', str(clip), '-vf', vf,
                        '-c:v', 'libx264', '-preset', 'fast', '-pix_fmt', 'yuv420p',
                        '-color_primaries', 'bt709', '-color_trc', 'bt709', '-colorspace', 'bt709',
                        '-y', str(sdr_out)
                    ])
                    out_meta = server.probe(sdr_out)
                    self.assertFalse(out_meta['hdr'], name)

                # SDR clips should NOT inject HDR tone-mapping
                self.assertNotIn('tonemap', rr.clip_filter({'width': 1080, 'height': 1920, 'hdr': False}, 1080, 1920, 30))

                # End-to-end basic export on an HDR clip succeeds without hard rejection and preserves original
                hlg_path = src_dir / 'hlg.mp4'
                orig_hash = hashlib.sha256(hlg_path.read_bytes()).hexdigest()
                p = server.create('HDR Test', str(src_dir))
                aid = next(a['id'] for a in p['assets'] if a['name'] == 'hlg.mp4')
                p['renderer'] = 'basic'
                p['timeline'] = [{'id': 'c1', 'asset': aid, 'start': 0, 'end': 0.35, 'text': '', 'mute': True}]
                server.save(p)
                server.export(p['id'], {})
                exp = server.project(p['id'])['exports'][-1]
                self.assertFalse(server.probe(Path(exp['path']))['hdr'])
                self.assertEqual(hashlib.sha256(hlg_path.read_bytes()).hexdigest(), orig_hash)

                # Remotion & Hyperframes clip prep also accept HDR without hard rejection
                if rm.ready():
                    out_rm = root / 'rm_prep'
                    out_rm.mkdir()
                    p_rm = {**p, 'renderer': 'remotion', 'ratio': '16:9', 'export_settings': {'resolution': '1080', 'fps': 30}}
                    folder, _ = rm.prepare(p_rm, out_rm, server.probe, server.command, server.FONT, {})
                    self.assertFalse(server.probe(folder / 'public/clip-0.mp4')['hdr'])
                if hf.ready():
                    out_hf = root / 'hf_prep'
                    out_hf.mkdir()
                    p_hf = {**p, 'renderer': 'hyperframes', 'ratio': '16:9', 'export_settings': {'resolution': '1080', 'fps': 30}}
                    folder, *_ = hf.compile_project(p_hf, out_hf, server.probe, server.command, server.FONT, {})
                    self.assertFalse(server.probe(folder / 'clip-0.mp4')['hdr'])
            finally:
                server.DATA = old_data


class RenderingAndMotionParityTests(unittest.TestCase):
    def test_layers_js_aspect_ratio_scaling_isolation_and_exit_motion(self):
        js = r"""
const assert = require('assert');
const layers = require('./layers.js');
const bank = require('./bank_motion.js');

const baseText = {
  type: 'text', text: 'صادق ستوديو', start: 0, end: 2,
  x: 50, y: 65, width: 70, fontSize: 64, color: '#ffffff'
};

// 1. 16:9 vs 9:16 identical fontSize (no 1.78x blowup) + backward-compatible 1-arg call
const s916 = layers.style(baseText, 1, 1080, 1920);
const s169 = layers.style(baseText, 1, 1920, 1080);
assert.strictEqual(s916.fontSize, '64px');
assert.strictEqual(s169.fontSize, '64px');
assert.strictEqual(layers.style(baseText, 1, 3840, 2160).fontSize, '128px');
assert.strictEqual(layers.style(baseText, 1, 2160, 3840).fontSize, '128px');
assert.strictEqual(layers.style(baseText, 1, 540).fontSize, '32px');
assert.strictEqual(layers.style(baseText, 1).fontSize, '64px');

// 2. Arabic text isolation
assert.strictEqual(s916.isolation, 'isolate');
assert.strictEqual(layers.style({...baseText, type: 'image'}, 1, 1080, 1920).isolation, undefined);

// 3. Karaoke deterministic frame-clocked color without CSS transition
const kLayer = {
  ...baseText, color: '#ffffff', highlightColor: '#0000ff',
  karaoke: [{text: 'صادق', start: 0.2, end: 0.8}, {text: 'ستوديو', start: 0.8, end: 1.4}]
};
const rMid = bank.runs(kLayer, 0.5);
const rRamp = bank.runs(kLayer, 0.235);
assert.strictEqual(rMid[0].style.transition, undefined);
assert.strictEqual(rMid[0].style.color, '#0000ff');
assert.strictEqual(rMid[2].style.color, '#ffffff');
assert.notStrictEqual(rRamp[0].style.color, '#ffffff');
assert.notStrictEqual(rRamp[0].style.color, '#0000ff');
// Seeking back produces exact identical result
assert.deepStrictEqual(bank.runs(kLayer, 0.235), rRamp);

// 4. No double-transform on riseUp / wordDrop / wordPath for text layers (image still animates container)
for (const m of ['riseUp', 'wordDrop', 'wordPath']) {
  const stText = layers.style({...baseText, bankMotion: m, enterDuration: 0.6}, 0.1, 1080, 1920);
  assert.ok(stText.transform.includes('translate(0em,0em)'), m + ' container should not double-translate text: ' + stText.transform);
  const wordRuns = bank.runs({...baseText, bankMotion: m, enterDuration: 0.6}, 0.1).filter(r => r.text.trim());
  assert.ok(wordRuns.some(r => r.style.transform && !r.style.transform.includes('(0em)')), m + ' word spans should animate');
  const stImg = layers.style({...baseText, type: 'image', bankMotion: m, enterDuration: 0.6}, 0.1, 1080, 1920);
  assert.ok(!stImg.transform.includes('translate(0em,0em)'), m + ' image layer must still animate container: ' + stImg.transform);
}

// 5. bankMotion preserves motion.js exitMotion (pop / kinetic / blur)
const exitPop = layers.style({...baseText, motion: 'fade', bankMotion: 'riseUp', enterDuration: 0.3, exitDuration: 0.4, exitMotion: 'pop'}, 1.9, 1080, 1920);
const scaleMatch = exitPop.transform.match(/scale\(([0-9.]+)\)/);
assert.ok(scaleMatch && Number(scaleMatch[1]) < 0.99, 'exitMotion pop must not be clobbered: ' + exitPop.transform);

const exitKin = layers.style({...baseText, motion: 'fade', bankMotion: 'riseUp', enterDuration: 0.3, exitDuration: 0.4, exitMotion: 'kinetic'}, 1.9, 1080, 1920);
const yMatch = exitKin.transform.match(/translate\([^,]+,(-?[0-9.]+)em\)/);
assert.ok(yMatch && Number(yMatch[1]) < -0.01, 'exitMotion kinetic must not be clobbered: ' + exitKin.transform);

const exitBlur = layers.style({...baseText, motion: 'fade', bankMotion: 'rubberPop', enterDuration: 0.3, exitDuration: 0.4, exitMotion: 'blur'}, 1.9, 1080, 1920);
const blurMatch = exitBlur.filter.match(/blur\(([0-9.]+)em\)/);
assert.ok(blurMatch && Number(blurMatch[1]) > 0.01, 'exitMotion blur must not be clobbered: ' + exitBlur.filter);

// 6. Arabic-safe decrypt: never scrambles Arabic words mid-ligature
const decAr = bank.runs({...baseText, text: 'صادق ستوديو AI', bankMotion: 'decrypt', enterDuration: 0.8}, 0.1);
const arTokens = decAr.filter(r => r.text.trim());
assert.strictEqual(arTokens[0].text, 'صادق');
assert.strictEqual(arTokens[1].text, 'ستوديو');
assert.ok(arTokens[0].style.filter && arTokens[0].style.filter.includes('blur('));
assert.ok(typeof arTokens[0].style.opacity === 'number' && arTokens[0].style.opacity < 1);
const decSettled = bank.runs({...baseText, text: 'صادق ستوديو AI', bankMotion: 'decrypt', enterDuration: 0.8}, 1.5);
assert.strictEqual(decSettled.map(r => r.text).join(''), 'صادق ستوديو AI');
assert.strictEqual(decSettled[0].style.filter, 'blur(0em)');
"""
        subprocess.run([hf.node(), '-e', js], cwd=server.ROOT, check=True)

    def test_alexandria_font_weight_and_academy_hook_parity(self):
        css = (server.ROOT / 'style.css').read_text()
        self.assertIn("font-family:LayerAlexandria;src:url('/font-alexandria.ttf');font-weight:100 900", css)

        remotion_jsx = (server.ROOT / 'remotion/index.jsx').read_text()
        self.assertIn("weight:'100 900'", remotion_jsx)
        self.assertIn('academy-tag', remotion_jsx)
        self.assertIn('الأكاديمية · AI', remotion_jsx)
        self.assertIn('hook-accent', remotion_jsx)
        self.assertIn('layerStyles.style(layer,frame/fps,width,height)', remotion_jsx)

        with tempfile.TemporaryDirectory() as t:
            p = {
                'ratio': '16:9',
                'typography': {'font': 'Alexandria', 'style': 'academy'},
                'profile': {'colors': ['#2B0710', '#f2eee5']},
                'assets': [{'id': 'a', 'path': str(Path(t) / 'src.mp4')}],
                'timeline': [{'asset': 'a', 'start': 0, 'end': 1.5, 'text': 'السطر الأول\nالسطر الثاني'}],
                'layers': [],
            }
            with patch('render_runtime.cached_clip'):
                folder, *_ = hf.compile_project(
                    p, Path(t), lambda _: {'audio': False, 'hdr': False, 'width': 1920, 'height': 1080},
                    lambda *_: None, server.FONT
                )
            html_out = (folder / 'index.html').read_text()
            self.assertIn('font-family:LayerAlexandria;src:url(layer-alexandria.ttf);font-weight:100 900', html_out)
            self.assertIn('StudioLayers.style(l,clock.time,1920,1080)', html_out)
            self.assertIn('academy-tag', html_out)
            self.assertIn('hook-accent', html_out)


class ServerHygieneAndCacheTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.old_data = server.DATA
        server.DATA = self.root / 'data'
        self.src = self.root / 'source'
        self.src.mkdir()
        self.clip = self.src / 'clip.mp4'
        server.command([
            server.FFMPEG, '-v', 'error', '-f', 'lavfi', '-i', 'color=c=navy:s=180x320:r=30:d=1',
            '-f', 'lavfi', '-i', 'sine=frequency=440:duration=1',
            '-c:v', 'libx264', '-c:a', 'aac', '-shortest', '-y', str(self.clip)
        ])
        self.p = server.create('مشروع صيانة', str(self.src))
        self.p['analysis_at'] = 1
        pm.pin(self.p, {'about': 'هوية', 'style': 'بسيط'})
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
        server.STATUS_CACHE.pop((str(server.DATA), self.p['id']), None)
        server.DATA = self.old_data
        self.tmp.cleanup()

    def _plan(self, **extra):
        aid = self.p['assets'][0]['id']
        ctx = self.client.context(self.p['id'], [aid])
        plan = {k: ctx[k] for k in ['project_id', 'memory_revision', 'base_fingerprint', 'selected_assets', 'asset_fingerprints']}
        plan.update(renderer='remotion', clips=[{'asset': aid, 'start': 0, 'end': 0.7, 'text': 'مرحبا', 'motion': 'plain'}])
        plan.update(extra)
        return plan

    def test_draft_begins_work_before_mutation_and_saves_once(self):
        aid = self.p['assets'][0]['id']
        # Seed work A first
        w_a = self.client.call('/api/agent-plan', self._plan(renderer='basic', title='عمل قديم'))['work_id']
        old_snap = works.snapshot(server.DATA / self.p['id'], w_a).read_bytes()

        observed = []
        orig_begin = works.begin
        orig_save = server.save

        def spy_begin(p, *args, **kwargs):
            observed.append(('begin', copy.deepcopy(p['timeline']), copy.deepcopy(p.get('layers', []))))
            return orig_begin(p, *args, **kwargs)

        def spy_save(p):
            observed.append(('save', p.get('active_work_id')))
            return orig_save(p)

        fake_result = {'reason': 'مسودة جديدة', 'clips': [{'asset': aid, 'start': 0.1, 'end': 0.6, 'text': 'جديد', 'motion': 'plain', 'textY': 60, 'textStart': 0.0, 'textEnd': 0.4}]}
        with patch.object(server, 'analyze_one'), patch.object(server, 'learn_memory'), \
             patch.object(server, 'draft_context', return_value=('', [], [])), \
             patch.object(server, 'ask_agent', return_value=fake_result), \
             patch.object(works, 'begin', side_effect=spy_begin), \
             patch.object(server, 'save', side_effect=spy_save):
            server.draft(self.p['id'], 'طلب جديد', {}, [aid], production=True)

        # works.begin ran while p still had old work's timeline, and save() ran exactly once
        begins = [x for x in observed if x[0] == 'begin']
        saves = [x for x in observed if x[0] == 'save']
        self.assertEqual(len(begins), 1)
        self.assertEqual(begins[0][1][0]['text'], 'مرحبا')
        self.assertEqual(len(saves), 1)
        # Old work snapshot completely untouched; new work has clean empty history
        self.assertEqual(works.snapshot(server.DATA / self.p['id'], w_a).read_bytes(), old_snap)
        new_wid = server.project(self.p['id'])['active_work_id']
        self.assertNotEqual(new_wid, w_a)
        self.assertEqual(list((works.snapshot(server.DATA / self.p['id'], new_wid).parent / 'history').glob('*.json')), [])

    def test_produce_endpoint_accepts_remotion_when_hyperframes_unavailable(self):
        aid = self.p['assets'][0]['id']
        p = server.project(self.p['id'])
        p['renderer'] = 'remotion'
        server.save(p)
        with patch.object(hf, 'ready', return_value=False), patch.object(rm, 'ready', return_value=True), \
             patch.object(server, 'run_job', return_value={'running': True, 'kind': 'produce'}) as run_job:
            res = self.client.call('/api/produce', {'id': p['id'], 'request': 'جرب', 'assets': [aid]})
            self.assertTrue(res['running'])
            run_job.assert_called_once()
        # Neither renderer ready -> clear error
        with patch.object(hf, 'ready', return_value=False), patch.object(rm, 'ready', return_value=False):
            with self.assertRaises(ValueError):
                self.client.call('/api/produce', {'id': p['id'], 'request': 'جرب', 'assets': [aid]})

    def test_basic_export_muted_motion_audio_map_and_hf_node(self):
        aid = self.p['assets'][0]['id']
        p = server.project(self.p['id'])
        p['renderer'] = 'basic'
        p['motion_style'] = 'kinetic'
        p['timeline'] = [{'id': 'm1', 'asset': aid, 'start': 0, 'end': 0.5, 'text': 'حركة صامتة', 'motion': 'kinetic', 'mute': True}]
        server.save(p)

        seen_cmds = []
        orig_cmd = server.command

        def track_cmd(cmd, timeout=180, **kwargs):
            seen_cmds.append(cmd)
            return orig_cmd(cmd, timeout, **kwargs)

        with patch.object(server, 'command', side_effect=track_cmd):
            server.export(p['id'], {})

        node_cmds = [c for c in seen_cmds if len(c) > 1 and str(c[1]).endswith(('.cjs',))]
        self.assertTrue(node_cmds)
        for c in node_cmds:
            self.assertEqual(c[0], hf.node())
        ffmpeg_part = next(c for c in seen_cmds if any(str(x).endswith('part-0.mp4') for x in c))
        map_idx = [i for i, x in enumerate(ffmpeg_part) if x == '-map']
        self.assertEqual(ffmpeg_part[map_idx[1] + 1], '2:a:0')
        exp = server.project(p['id'])['exports'][-1]
        self.assertTrue(Path(exp['path']).is_file())
        self.assertTrue(server.probe(Path(exp['path']))['audio'])

    def test_versions_hygiene_skip_non_mutations_and_prune_to_50(self):
        aid = self.p['assets'][0]['id']
        w1 = self.client.call('/api/agent-plan', self._plan(renderer='basic', title='أول'))['work_id']
        w2 = self.client.call('/api/agent-plan', self._plan(renderer='basic', title='ثاني'))['work_id']
        versions_dir = server.DATA / self.p['id'] / 'versions'
        before = len(list(versions_dir.glob('*.json')))

        # Non-mutating endpoints MUST NOT add snapshots to versions/
        self.client.call('/api/work-open', {'id': self.p['id'], 'work_id': w1})
        self.client.call('/api/rescan', {'id': self.p['id']})
        self.client.call('/api/asset', {'id': self.p['id'], 'asset': aid})
        self.assertEqual(len(list(versions_dir.glob('*.json'))), before)

        # Save once then undo: save adds 1, undo adds 0
        p_now = self.client.call('/api/project/' + self.p['id'])['project']
        tl = copy.deepcopy(p_now['timeline'])
        tl[0]['text'] = 'معدّل'
        self.client.call('/api/save', {'id': self.p['id'], 'work_id': w1, 'timeline': tl, 'renderer': 'basic'})
        after_save = len(list(versions_dir.glob('*.json')))
        self.assertEqual(after_save, before + 1)
        self.client.call('/api/undo', {'id': self.p['id']})
        self.assertEqual(len(list(versions_dir.glob('*.json'))), after_save)

        # Pruning caps versions/ at MAX_VERSION_SNAPSHOTS (50)
        p_obj = server.project(self.p['id'])
        for _ in range(60):
            server.history(p_obj)
        files = sorted(versions_dir.glob('*.json'))
        self.assertEqual(len(files), server.MAX_VERSION_SNAPSHOTS)

    def test_lightweight_status_endpoint(self):
        w1 = self.client.call('/api/agent-plan', self._plan(renderer='basic', title='حالة'))['work_id']
        server.JOBS[self.p['id']] = {'running': True, 'kind': 'export', 'progress': 42.5}
        with patch.object(server, 'project', side_effect=AssertionError('status must not load full project')), \
             patch.object(server, 'public_project', side_effect=AssertionError('status must not call public_project')):
            st = self.client.call('/api/status/' + self.p['id'])
        self.assertEqual(st['project_id'], self.p['id'])
        self.assertEqual(st['active_work_id'], w1)
        self.assertEqual(st['memory_revision'], st['revision'])
        self.assertTrue(st['running'])
        self.assertEqual(st['job']['progress'], 42.5)
        self.assertIsInstance(st['updated_at'], (int, float))

    def test_agent_plan_extended_fields_and_conflict_guards(self):
        aid = self.p['assets'][0]['id']
        sound = self.root / 'vo.wav'
        server.command([server.FFMPEG, '-v', 'error', '-f', 'lavfi', '-i', 'sine=frequency=330:duration=1', '-y', str(sound)])
        p = server.project(self.p['id'])
        p['voiceover_assets'] = [{'id': 'vo1', 'path': str(sound), 'duration': 1.0, 'sha256': hashlib.sha256(sound.read_bytes()).hexdigest()}]
        server.save(p)

        plan = self._plan(
            typography={'font': 'Alexandria', 'style': 'academy'},
            motion_style='kinetic',
            voiceover={'asset': 'vo1', 'enabled': True, 'trimStart': 0, 'trimEnd': 0.5, 'offset': 0, 'gain': 0.8, 'originalGain': 0.6},
            style_pack='studio-wall-depth',
            caption_track={'enabled': True, 'theme': 'chest_whisper', 'y': 63, 'phrases': [{'id': 'p1', 'start': 0, 'end': 0.5, 'text': 'مرحبا'}]},
            audio_tracks={'music': {'volumeDb': -18}, 'sfx': [{'preset': 'whoosh_soft', 'at': 0.2}]},
            v2_clips=[{'asset': aid, 'mode': 'pip', 'at': 0.1, 'duration': 0.4}],
            film_finish={'grainOpacity': 0.08, 'vignetteStrength': 0.15},
        )
        # Reject foreign asset in v2_clips
        bad_v2 = copy.deepcopy(plan)
        bad_v2['v2_clips'] = [{'asset': 'foreign_asset', 'mode': 'cutaway'}]
        with self.assertRaises(ValueError):
            self.client.call('/api/agent-plan', bad_v2)

        # Reject invalid conflict tokens
        bad_rev = copy.deepcopy(plan)
        bad_rev['memory_revision'] = -1
        with self.assertRaises(ValueError):
            self.client.call('/api/agent-plan', bad_rev)

        res = self.client.call('/api/agent-plan', plan)
        saved = server.project(self.p['id'])
        self.assertEqual(saved['typography'], {'font': 'Alexandria', 'style': 'academy'})
        self.assertEqual(saved['motion_style'], 'kinetic')
        self.assertTrue(saved['voiceover']['enabled'])
        self.assertEqual(saved['style_pack'], 'studio-wall-depth')
        self.assertEqual(saved['caption_track']['theme'], 'chest_whisper')
        self.assertEqual(saved['audio_tracks']['sfx'][0]['preset'], 'whoosh_soft')
        self.assertEqual(saved['v2_clips'][0]['asset'], aid)
        self.assertEqual(saved['film_finish']['grainOpacity'], 0.08)

        # Stale base_fingerprint still rejected after mutation
        with self.assertRaises(ValueError):
            self.client.call('/api/agent-plan', plan)

        # Editing the same work via work_id works and preserves conflict guards
        plan2 = self._plan(work_id=res['work_id'], style_pack='glass-clarity')
        self.client.call('/api/agent-plan', plan2)
        self.assertEqual(server.project(self.p['id'])['style_pack'], 'glass-clarity')

    @unittest.skipUnless(rm.ready(), 'local Remotion dependencies required')
    def test_remotion_persistent_webpack_bundle_cache(self):
        cache_dir = self.root / 'shared-bundle-cache'
        with patch.dict(os.environ, {'SADEQ_REMOTION_BUNDLE_CACHE': str(cache_dir)}):
            plan = self._plan(renderer='remotion', clips=[{'asset': self.p['assets'][0]['id'], 'start': 0, 'end': 0.4, 'text': 'أول'}])
            self.client.call('/api/agent-plan', plan)
            server.export(self.p['id'], {})
            exp1 = Path(server.project(self.p['id'])['exports'][-1]['path'])
            t1 = json.loads((exp1.parent / 'remotion/runner-timing.json').read_text())
            self.assertFalse(t1['bundleCacheHit'])
            self.assertTrue(any((d / 'bundle.js').is_file() for d in cache_dir.iterdir() if d.is_dir()))

            # Second export with different copy MUST hit persistent bundle cache
            plan2 = self._plan(renderer='remotion', clips=[{'asset': self.p['assets'][0]['id'], 'start': 0.2, 'end': 0.6, 'text': 'ثاني'}])
            self.client.call('/api/agent-plan', plan2)
            server.export(self.p['id'], {})
            exp2 = Path(server.project(self.p['id'])['exports'][-1]['path'])
            t2 = json.loads((exp2.parent / 'remotion/runner-timing.json').read_text())
            self.assertTrue(t2['bundleCacheHit'])
            self.assertLess(t2['bundleSeconds'], 1.0)
            self.assertEqual(server.probe(exp2)['width'], 1080)
            self.assertEqual(server.probe(exp2)['height'], 1920)


if __name__ == '__main__':
    unittest.main()
