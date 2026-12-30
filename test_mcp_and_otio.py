"""Comprehensive tests for mcp_server.py, otio_export.py, and sync_local_skills.py."""
from __future__ import annotations

import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import export_qa
import mcp_server
import otio_export
import reference_gateway
import review_notes
import style_compiler
import sync_local_skills

REPO_ROOT = Path(__file__).resolve().parent


class _MockStudioState:
    """Thread-safe in-memory state backing our local loopback mock Studio HTTP server."""

    def __init__(self, tmp_root: Path) -> None:
        self.root = tmp_root
        self.data_dir = tmp_root / 'data'
        self.source_dir = tmp_root / 'source_media'
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.source_dir.mkdir(parents=True, exist_ok=True)

        self.src_a = self.source_dir / 'speaker_take.mp4'
        self.src_b = self.source_dir / 'product_broll.mp4'
        self.src_vo = self.data_dir / 'a1b2c3d4e5f6' / 'voiceovers' / 'vo1' / 'audio.wav'
        self.src_music = self.data_dir / 'a1b2c3d4e5f6' / 'voiceovers' / 'mus1' / 'audio.wav'
        self.src_a.write_bytes(b'MOCK-SOURCE-VIDEO-A-READ-ONLY')
        self.src_b.write_bytes(b'MOCK-SOURCE-VIDEO-B-READ-ONLY')
        self.src_vo.parent.mkdir(parents=True, exist_ok=True)
        self.src_music.parent.mkdir(parents=True, exist_ok=True)
        self.src_vo.write_bytes(b'MOCK-VO-WAV')
        self.src_music.write_bytes(b'MOCK-MUSIC-WAV')

        self.src_a_sha = hashlib.sha256(self.src_a.read_bytes()).hexdigest()
        self.src_b_sha = hashlib.sha256(self.src_b.read_bytes()).hexdigest()

        self.pid = 'a1b2c3d4e5f6'
        self.wid = '112233445566'
        self.memory_revision = 4
        self.base_fp = 'fp_initial_0001'
        self.export_poll_count = 0
        self.export_started = False
        self.last_requests: list[tuple[str, str, object]] = []

        self.project: dict = {
            'id': self.pid,
            'name': 'استوديو صادق التجريبي',
            'source': str(self.source_dir),
            'analysis_at': 1700000000,
            'active_work_id': self.wid,
            'ratio': '9:16',
            'renderer': 'hybrid',
            'style_pack': 'studio-wall-depth',
            'export_settings': {'resolution': '1080', 'fps': 30},
            'typography': {'font': 'Alexandria', 'style': 'classic'},
            'profile': {'colors': ['#121820', '#E8A838']},
            'project_memory': {
                'version': 1,
                'revision': self.memory_revision,
                'learned': {
                    'about': 'علامة تجريبية في بغداد',
                    'style': 'واضح وحديث',
                    'evidence': [],
                    'uncertainties': [],
                },
                'overrides': {},
            },
            'memory_view': {
                'identity': {'about': 'علامة تجريبية في بغداد', 'style': 'واضح وحديث'},
                'render_style': {'colors': ['#121820', '#E8A838']},
            },
            'memory_files': [
                {'name': 'PROJECT.md', 'path': str(self.data_dir / self.pid / 'PROJECT.md')},
            ],
            'work_list': [
                {'id': self.wid, 'title': 'ريل تجريبي', 'active': True, 'export_count': 0},
            ],
            'assets': [
                {'id': 'asset_a', 'name': 'speaker_take.mp4', 'path': str(self.src_a), 'duration': 20.0},
                {'id': 'asset_b', 'name': 'product_broll.mp4', 'path': str(self.src_b), 'duration': 10.0},
            ],
            'voiceover_assets': [
                {'id': 'vo1', 'name': 'narration.wav', 'path': str(self.src_vo), 'duration': 6.0, 'kind': 'voiceover'},
                {'id': 'mus1', 'name': 'ambient_bed.wav', 'path': str(self.src_music), 'duration': 30.0, 'kind': 'music'},
            ],
            'overlay_assets': [],
            'timeline': [
                {
                    'id': 'c1',
                    'asset': 'asset_a',
                    'start': 1.0,
                    'end': 6.0,
                    'text': '',
                    'motion': 'inherit',
                    'textY': 63.0,
                    'mute': False,
                    'audioLagMs': 200.0,
                    'camera': {'mode': 'punchIn', 'scale': 1.12, 'anchorX': 50.0, 'anchorY': 36.0},
                    'transitionOut': {'type': 'lightLeak', 'duration': 0.3, 'sfx': 'whoosh_soft'},
                },
                {
                    'id': 'c2',
                    'asset': 'asset_a',
                    'start': 8.0,
                    'end': 13.0,
                    'text': '',
                    'motion': 'inherit',
                    'textY': 63.0,
                    'mute': False,
                    'audioLeadMs': 300.0,
                },
            ],
            'v2_clips': [
                {
                    'id': 'b1',
                    'asset': 'asset_b',
                    'start': 0.5,
                    'end': 3.0,
                    'at': 2.0,
                    'duration': 2.5,
                    'mode': 'pip',
                    'pipRect': {'x': 44.0, 'y': 23.0, 'width': 44.0, 'height': 30.0, 'borderRadius': 20.0},
                    'mute': True,
                },
            ],
            'caption_track': {
                'enabled': True,
                'theme': 'one_loud_word',
                'y': 63.0,
                'phrases': [
                    {
                        'id': 'cap_0001',
                        'start': 0.2,
                        'end': 2.2,
                        'text': 'اليوم نشوف 80% فرق',
                        'bidiText': 'اليوم نشوف <bdi dir="ltr">80%</bdi> فرق',
                        'words': [
                            {'text': 'اليوم', 'start': 0.2, 'end': 0.6, 'emphasis': False},
                            {'text': 'نشوف', 'start': 0.6, 'end': 1.1, 'emphasis': False},
                            {'text': '80%', 'start': 1.1, 'end': 1.6, 'emphasis': True},
                            {'text': 'فرق', 'start': 1.6, 'end': 2.2, 'emphasis': False},
                        ],
                    },
                ],
            },
            'layers': [
                {
                    'id': 'locked01',
                    'type': 'text',
                    'name': 'شعار مقفول',
                    'text': 'مقفول يدوياً',
                    'start': 0.0,
                    'end': 3.0,
                    'x': 20.0,
                    'y': 15.0,
                    'width': 30.0,
                    'locked': True,
                },
                {
                    'id': 'depth01',
                    'type': 'depthTitle',
                    'name': 'عنوان عمق',
                    'text': 'تصميم سريع',
                    'start': 0.1,
                    'end': 2.5,
                    'x': 50.0,
                    'y': 27.0,
                    'width': 84.0,
                    'zPlane': 'behind_subject',
                    'sourceMacroId': 'hook',
                    'locked': False,
                },
            ],
            'audio_tracks': {
                'voiceover': {'enabled': True, 'asset': 'vo1', 'trimStart': 0.5, 'trimEnd': 4.5, 'offset': 1.0, 'gain': 1.0},
                'music': {'enabled': True, 'asset': 'mus1', 'volumeDb': -15.0, 'duckDb': -16.0, 'startOffset': 2.0},
                'sfx': [
                    {'id': 'sfx1', 'preset': 'whoosh_soft', 'at': 4.85, 'volumeDb': -20.0, 'pitchJitter': 0.04},
                    {'id': 'sfx2', 'preset': 'tick_muted', 'at': 6.0, 'volumeDb': -21.0, 'pitchJitter': 0.04},
                ],
                'targetLufs': -14.0,
            },
            'edit_spec': {
                'schema_version': 'sadeq.edit_spec.v1',
                'style_pack': 'studio-wall-depth',
                'aspect': '9:16',
                'clips': [
                    {'id': 'c1', 'asset': 'asset_a', 'start': 1.0, 'end': 6.0},
                    {'id': 'c2', 'asset': 'asset_a', 'start': 8.0, 'end': 13.0},
                ],
                'beats': [
                    {'id': 'hook', 'macro': 'depth_hook_title', 'at': 0.1, 'duration': 2.4, 'headline': 'تصميم سريع'},
                ],
            },
            'exports': [],
        }

        self.transcript_a = {
            'status': 'done',
            'text': 'اليوم نشوف 80% فرق حقيقي بالمونتاج في بغداد',
            'annotated_transcript': '[0.20-2.20] اليوم نشوف **80%** فرق [pause:210ms] حقيقي بالمونتاج',
            'segments': [
                {
                    'start': 1.2,
                    'end': 5.1,
                    'text': 'اليوم نشوف 80% فرق حقيقي في بغداد',
                    'words': [
                        {'text': 'اليوم', 'start': 1.2, 'end': 1.6, 'emphasis': 0.2},
                        {'text': 'نشوف', 'start': 1.6, 'end': 2.1, 'emphasis': 0.3},
                        {'text': '80%', 'start': 2.1, 'end': 2.6, 'emphasis': 0.95},
                        {'text': 'فرق', 'start': 2.6, 'end': 3.2, 'emphasis': 0.4},
                        {'text': 'حقيقي', 'start': 3.5, 'end': 4.2, 'emphasis': 0.7},
                        {'text': 'في', 'start': 4.2, 'end': 4.4, 'emphasis': 0.1},
                        {'text': 'بغداد', 'start': 4.4, 'end': 5.1, 'emphasis': 0.85},
                    ],
                },
                {
                    'start': 8.5,
                    'end': 9.8,
                    'text': 'اشتركوا في القناة شكرا للمشاهدة',
                    'words': [
                        {'text': 'اشتركوا', 'start': 8.5, 'end': 8.505},
                        {'text': 'في', 'start': 8.505, 'end': 8.51},
                        {'text': 'القناة', 'start': 8.51, 'end': 8.515},
                    ],
                },
            ],
            'words': [
                {'text': 'اليوم', 'start': 1.2, 'end': 1.6, 'emphasis': 0.2},
                {'text': 'نشوف', 'start': 1.6, 'end': 2.1, 'emphasis': 0.3},
                {'text': '80%', 'start': 2.1, 'end': 2.6, 'emphasis': 0.95},
                {'text': 'فرق', 'start': 2.6, 'end': 3.2, 'emphasis': 0.4},
                {'text': 'حقيقي', 'start': 3.5, 'end': 4.2, 'emphasis': 0.7},
                {'text': 'في', 'start': 4.2, 'end': 4.4, 'emphasis': 0.1},
                {'text': 'بغداد', 'start': 4.4, 'end': 5.1, 'emphasis': 0.85},
            ],
        }

        # Seed two realistic timestamped review notes (1 open, 1 resolved) using real review_notes.py
        self.note_open = review_notes.add_note(
            self.data_dir,
            self.pid,
            self.wid,
            self.project,
            t=1.2,
            text='أخّر عنوان الهوك 0.3 ثانية ووضّح الرقم',
            category='card',
            x=48.0,
            y=28.0,
            export_version='v_test',
        )
        self.note_resolved = review_notes.add_note(
            self.data_dir,
            self.pid,
            self.wid,
            self.project,
            t=3.0,
            text='خفض الموسيقى شوية',
            category='audio',
            export_version='v_test',
        )
        review_notes.resolve_notes(
            self.data_dir,
            self.pid,
            self.wid,
            [self.note_resolved['id']],
            resolution='تم خفض مستوى الموسيقى -2dB',
        )


def _make_mock_handler(state: _MockStudioState):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args) -> None:
            return

        def _send(self, obj: object, code: int = 200) -> None:
            raw = json.dumps(obj, ensure_ascii=False).encode('utf-8')
            self.send_response(code)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path
            qs = parse_qs(parsed.query)
            state.last_requests.append(('GET', path, qs))

            if path == '/api/projects':
                return self._send([{
                    'id': state.pid,
                    'name': state.project['name'],
                    'source': state.project['source'],
                    'analysis_at': state.project['analysis_at'],
                }])

            if path == '/api/health':
                return self._send({
                    'studio_version': '1.0.0',
                    'hybrid': True,
                    'remotion': True,
                    'hyperframes': True,
                    'ffmpeg': True,
                    'vision_cutout': True,
                })

            if path == f'/api/project/{state.pid}':
                return self._send({
                    'project': state.project,
                    'edit_fingerprint': state.base_fp,
                    'job': {'running': False},
                })

            if path == f'/api/video/{state.pid}/asset_a':
                return self._send({
                    'record': {
                        'analysis': {'summary': 'متحدث يشرح ميزة المونتاج السريع'},
                        'transcript': state.transcript_a,
                        'visual_anchors': {
                            'face_box': {'cx': 50.0, 'cy': 31.0, 'w': 30.0, 'h': 26.0},
                            'p5_black_rgb': [16, 15, 14],
                            'p95_white_rgb': [242, 240, 235],
                        },
                    },
                    'stale': False,
                    'source_fingerprint': 'src_fp_a',
                    'speech_picks': {'takes': [{'start': 1.0, 'end': 6.0}]},
                })

            if path == f'/api/video/{state.pid}/asset_b':
                return self._send({
                    'record': {'analysis': {'summary': 'لقطة منتج واضحة'}},
                    'stale': False,
                    'source_fingerprint': 'src_fp_b',
                    'speech_picks': None,
                })

            if path == f'/api/search-media/{state.pid}':
                q = (qs.get('q') or [''])[0]
                return self._send({
                    'project_id': state.pid,
                    'query': q,
                    'matched': 1,
                    'results': [
                        {
                            'asset_id': 'asset_a',
                            'name': 'speaker_take.mp4',
                            'score': 0.94,
                            'snippet': 'اليوم نشوف 80% فرق حقيقي بالمونتاج',
                        },
                    ],
                })

            if path == '/api/fonts':
                return self._send({
                    'fonts': [
                        {'family': 'Alexandria', 'arabic': True, 'variable': True, 'weights': [100, 400, 700, 900]},
                        {'family': 'Noto Kufi Arabic', 'arabic': True, 'variable': True, 'weights': [400, 700, 900]},
                        {'family': 'Montserrat', 'arabic': False, 'variable': True, 'weights': [400, 700]},
                    ],
                })

            if path == '/api/style-packs':
                import style_packs as sp
                proj_param = (qs.get('project') or [None])[0]
                details = (qs.get('details') or ['0'])[0] == '1'
                if proj_param == state.pid:
                    packs = [sp.get_style_pack(pid, project_memory=state.project['memory_view']) for pid in sp.STYLE_PACK_IDS]
                    return self._send({'project_id': state.pid, 'style_packs': packs})
                return self._send({'style_packs': sp.list_style_packs(include_details=details)})

            if path == f'/api/status/{state.pid}':
                if state.export_started:
                    state.export_poll_count += 1
                    if state.export_poll_count < 2:
                        return self._send({
                            'project_id': state.pid,
                            'active_work_id': state.wid,
                            'running': True,
                            'job': {'running': True, 'status': 'rendering', 'phase': 'encode', 'progress': 55},
                        })
                    state.export_started = False
                    out_mp4 = state.data_dir / state.pid / 'exports' / 'v_test' / 'final.mp4'
                    out_mp4.parent.mkdir(parents=True, exist_ok=True)
                    out_mp4.write_bytes(b'MOCK-MP4')
                    exp_row = {
                        'work_id': state.wid,
                        'version': 'v_test',
                        'duration': 10.0,
                        'width': 1080,
                        'height': 1920,
                        'fps': 30,
                        'engine': 'hybrid',
                        'path': str(out_mp4),
                        'qa': {
                            'status': 'pass',
                            'passed': True,
                            'warnings_count': 0,
                            'failures_count': 0,
                            'summary_ar': 'جميع فحوصات التصدير الخمسة سليمة.',
                        },
                    }
                    state.project['exports'].append(exp_row)
                    return self._send({
                        'project_id': state.pid,
                        'active_work_id': state.wid,
                        'running': False,
                        'job': {'running': False, 'status': 'done', 'message': 'ok'},
                    })
                return self._send({
                    'project_id': state.pid,
                    'active_work_id': state.wid,
                    'running': False,
                    'job': {'running': False},
                })

            if path == f'/api/review/{state.pid}/{state.wid}':
                rev = review_notes.load_review(state.data_dir, state.pid, state.wid)
                brief = review_notes.build_agent_brief(state.project, state.project, rev)
                return self._send({
                    'ok': True,
                    'project_id': state.pid,
                    'project_name': state.project['name'],
                    'work_id': state.wid,
                    'work_title': 'ريل تجريبي',
                    'style_pack': state.project.get('style_pack'),
                    'exports': state.project['exports'],
                    'latest_export': state.project['exports'][-1] if state.project['exports'] else None,
                    'work': state.project,
                    'review': rev,
                    'agent_brief': brief,
                    'review_url': f'/review/{state.pid}/{state.wid}',
                })

            return self._send({'error': 'not found'}, 404)

        def do_POST(self) -> None:
            origin = self.headers.get('Origin')
            host = self.headers.get('Host')
            if origin != f'http://{host}':
                return self._send({'error': 'bad origin'}, 403)
            length = int(self.headers.get('Content-Length', 0))
            payload = json.loads(self.rfile.read(length).decode('utf-8')) if length else {}
            path = urlparse(self.path).path
            state.last_requests.append(('POST', path, payload))

            if path == '/api/compile-spec':
                spec = payload.get('spec')
                dry_run = bool(payload.get('dry_run', False))
                check = style_compiler.validate_edit_spec(spec)
                if not check['ok']:
                    return self._send({
                        'ok': False,
                        'error': check['errors'][0]['message'],
                        'errors': check['errors'],
                        'warnings': check['warnings'],
                    }, 400)
                if not dry_run:
                    if payload.get('base_fingerprint') != state.base_fp:
                        return self._send({'error': 'stale base_fingerprint'}, 409)
                    if payload.get('memory_revision') != state.memory_revision:
                        return self._send({'error': 'stale memory_revision'}, 409)
                compiled = style_compiler.compile_edit_spec(
                    spec,
                    project_memory=state.project['memory_view'],
                    aligned_transcripts={'asset_a': state.transcript_a},
                    existing_work=state.project,
                )
                if not dry_run:
                    state.base_fp = 'fp_after_compile_0002'
                    state.project['timeline'] = compiled['timeline']
                    state.project['layers'] = compiled['layers']
                    state.project['caption_track'] = compiled['caption_track']
                    state.project['audio_tracks'] = compiled['audio_tracks']
                    state.project['edit_spec'] = compiled['edit_spec']
                return self._send({
                    'ok': True,
                    'dry_run': dry_run,
                    'work_id': payload.get('work_id') or state.wid,
                    'edit_fingerprint': state.base_fp,
                    'work': compiled,
                    'warnings': compiled.get('warnings', []),
                    'errors': [],
                    'compiled_ms': compiled.get('compile_ms', 1.2),
                })

            if path == '/api/patch-beat':
                # Mirror live server.py: strictly enforce all 4 conflict tokens
                if payload.get('work_id') != state.wid:
                    return self._send({'error': 'work_id mismatch'}, 400)
                if payload.get('memory_revision') != state.memory_revision:
                    return self._send({'error': 'memory_revision mismatch'}, 400)
                if payload.get('base_fingerprint') != state.base_fp:
                    return self._send({'error': 'stale base_fingerprint'}, 409)
                if not isinstance(payload.get('asset_fingerprints'), dict) or payload['asset_fingerprints'].get('asset_a') != 'src_fp_a':
                    return self._send({'error': 'asset_fingerprints mismatch'}, 400)
                patched = style_compiler.patch_beat(
                    state.project,
                    payload['beat_id'],
                    payload['changes'],
                    project_memory=state.project['memory_view'],
                    aligned_transcripts={'asset_a': state.transcript_a},
                )
                state.base_fp = 'fp_after_patch_0003'
                state.project['layers'] = patched['layers']
                state.project['edit_spec'] = patched.get('edit_spec')
                return self._send({
                    'ok': True,
                    'work_id': payload['work_id'],
                    'beat_id': payload['beat_id'],
                    'edit_fingerprint': state.base_fp,
                    'work': patched,
                    'warnings': patched.get('warnings', []),
                })

            if path == '/api/preflight-sheet':
                png_path = state.data_dir / state.pid / 'works' / state.wid / 'preflight.png'
                png_path.parent.mkdir(parents=True, exist_ok=True)
                png_path.write_bytes(b'\x89PNG\r\n\x1a\nMOCK')
                return self._send({
                    'ok': True,
                    'path': str(png_path),
                    'url': f'/preflight/{state.pid}/{state.wid}/preflight.png',
                    'timestamps': payload.get('timestamps') or [0.2, 2.5, 5.0, 9.5],
                    'elapsed_ms': 1420.0,
                })

            if path == '/api/vision-matte':
                matte_path = state.data_dir / '.render-cache' / 'vision-mattes' / 'matte_a.mp4'
                matte_path.parent.mkdir(parents=True, exist_ok=True)
                matte_path.write_bytes(b'MOCK-MATTE')
                return self._send({
                    'ok': True,
                    'matte_path': str(matte_path),
                    'width': payload.get('width', 1080),
                    'height': payload.get('height', 1920),
                    'fps': payload.get('fps', 30.0),
                    'cached': False,
                    'duration_sec': 5.0,
                })

            if path == '/api/export':
                state.export_started = True
                state.export_poll_count = 0
                return self._send({
                    'running': True,
                    'status': 'running',
                    'renderer': payload.get('renderer', 'hybrid'),
                    'work_id': payload.get('work_id'),
                    'review_url': f'/review/{state.pid}/{payload.get("work_id") or state.wid}',
                })

            if path == f'/api/review/{state.pid}/{state.wid}/resolve':
                rev = review_notes.resolve_notes(
                    state.data_dir,
                    state.pid,
                    state.wid,
                    payload.get('note_ids') or [],
                    resolution=payload.get('resolution', ''),
                    reopen=bool(payload.get('reopen', False)),
                    status=payload.get('status'),
                )
                brief = review_notes.build_agent_brief(state.project, state.project, rev)
                return self._send({
                    'ok': True,
                    'review': rev,
                    'agent_brief': brief,
                })

            if path == '/api/extract-style':
                pack_slug = payload.get('pack_id') or 'custom-ref-look'
                if not str(pack_slug).startswith('custom-'):
                    pack_slug = f'custom-{pack_slug}'
                cs_path = state.data_dir / '.render-cache' / 'style-extract' / pack_slug / 'contact_sheet.png'
                cs_path.parent.mkdir(parents=True, exist_ok=True)
                cs_path.write_bytes(b'\x89PNG\r\n\x1a\nMOCK-STYLE-SHEET')
                pack_obj = {
                    'id': pack_slug,
                    'origin': 'extracted_reference',
                    'name_ar': payload.get('name', 'ستايل مرجعي'),
                    'name_en': payload.get('name', 'Reference Style'),
                    'respect_brand_memory': bool(payload.get('respect_brand_memory', True)),
                    'contact_sheet_path': str(cs_path),
                    'extracted_metrics': {
                        'cuts_count': 4,
                        'median_shot_sec': 2.1,
                        'pacing_profile': 'editorial',
                        'mood': 'dark_luxury',
                    },
                }
                return self._send({
                    'ok': True,
                    'pack': pack_obj,
                    'metrics': pack_obj['extracted_metrics'],
                    'contact_sheet_path': str(cs_path),
                    'contact_sheet_url': f'/style-extract/{pack_slug}/contact_sheet.png',
                })

            if path == '/api/export-qa':
                exp_ver = payload.get('export_version') or 'v_test'
                qa_report = {
                    'status': 'pass',
                    'passed': True,
                    'export_version': exp_ver,
                    'checks': [
                        {'name': 'stream_metadata', 'status': 'pass', 'message_ar': 'BT.709 وfaststart سليم.'},
                        {'name': 'black_frames', 'status': 'pass', 'message_ar': 'لا توجد إطارات سوداء.'},
                        {'name': 'frozen_frames', 'status': 'pass', 'message_ar': 'لا توجد إطارات متجمدة.'},
                        {'name': 'audio_loudness', 'status': 'pass', 'message_ar': 'الصوت -14.1 LUFS بدون تقطيع.'},
                        {'name': 'color_fidelity', 'status': 'pass', 'message_ar': 'تطابق الألوان ضمن الحد المسموح.'},
                    ],
                    'warnings': [],
                    'failures': [],
                    'summary_ar': 'فحص التصدير النهائي ناجح بالكامل.',
                    'elapsed_ms': 412.5,
                }
                return self._send({'ok': True, 'qa': qa_report})

            if path == '/api/audit-transcript':
                audit_report = export_qa.audit_transcript_quality(state.transcript_a)
                return self._send({'ok': True, 'audit': audit_report})

            if path == '/api/reference-gateway/analyze':
                ref_id = 'ref_mock_pin01'
                ref_dir = state.data_dir / '.render-cache' / 'reference-gateway' / ref_id
                ref_dir.mkdir(parents=True, exist_ok=True)
                hook_png = ref_dir / 'hook_strip.png'
                contact_png = ref_dir / 'contact_sheet.png'
                hook_png.write_bytes(b'\x89PNG\r\n\x1a\nMOCK-HOOK-STRIP')
                contact_png.write_bytes(b'\x89PNG\r\n\x1a\nMOCK-CONTACT-SHEET')
                pack_slug = payload.get('pack_id') or 'custom-pin-walktalk'
                if not str(pack_slug).startswith('custom-'):
                    pack_slug = f'custom-{pack_slug}'
                saved_pack_info = {
                    'id': pack_slug,
                    'origin': 'reference_gateway',
                    'name_ar': payload.get('name') or 'مرجع مشي وحوار',
                    'name_en': payload.get('name') or 'Walktalk Reference',
                    'respect_brand_memory': bool(payload.get('respect_brand_memory', True)),
                    'pack_path': str(state.data_dir / 'style-packs' / f'{pack_slug}.json'),
                } if payload.get('save_style_pack', True) else None
                report = {
                    'schema_version': reference_gateway.SCHEMA_VERSION,
                    'ref_id': ref_id,
                    'name': payload.get('name') or 'مرجع مشي وحوار',
                    'created_at': '2026-12-07T20:00:00Z',
                    'elapsed_sec': 1.24,
                    'source': {
                        'kind': 'pinterest_oembed' if payload.get('url') else 'local_file',
                        'platform': 'pinterest' if payload.get('url') else 'local',
                        'original': payload.get('url') or payload.get('video_path') or payload.get('asset_id'),
                        'downloaded': bool(payload.get('url')),
                    },
                    'video': {'duration': 18.4, 'width': 1080, 'height': 1920, 'fps': 30.0, 'aspect': '9:16'},
                    'pacing': {
                        'cuts_count': 6,
                        'asl_sec': 2.6,
                        'hook_asl_sec': 1.9,
                        'climax_min_shot_sec': 0.85,
                        'pacing_profile': 'editorial',
                        'in_shot_motion_energy': 0.42,
                    },
                    'color': {
                        'mood': 'warm_editorial',
                        'p5_black_rgb': [18, 16, 14],
                        'p95_white_rgb': [242, 236, 224],
                        'accent_hex': '#F5E6B8',
                        'headroom_calmness_score': 0.88,
                        'depth_canvas_suitable': True,
                    },
                    'visuals': {
                        'hook_strip_path': str(hook_png),
                        'contact_sheet_path': str(contact_png),
                        'hook_frame_count': 12,
                        'contact_frame_count': 12,
                    },
                    'ocr': {
                        'available': bool(payload.get('run_ocr', True)),
                        'detected_texts': [{'text': 'REFERENCE ONLY TITLE', 'zone': 'upper_depth'}],
                        'primary_script': 'latin',
                        'dominant_caption_zone': 'upper_depth',
                        'has_hero_scale_contrast': True,
                        'text_density_ratio': 0.75,
                    },
                    'audio': {
                        'available': bool(payload.get('run_audio_dsp', True)),
                        'integrated_lufs': -14.2,
                        'bpm': 118.0,
                        'beat_sync_ratio': 0.62,
                        'cut_sync_mode': 'beat_synced',
                        'has_music_bed': True,
                        'music_energy_profile': 'speech_dominant_ducked',
                        'sfx_events': [{'t': 1.9, 'cue': 'whoosh_soft'}],
                    },
                    'speech': {
                        'available': bool(payload.get('run_asr', True)),
                        'language': 'en',
                        'hook_line': 'REFERENCE ONLY SPEECH NEVER COPIED',
                        'speaking_rate_wps': 2.6,
                    },
                    'archetype': {
                        'archetype': 'walktalk-gold-depth',
                        'confidence': 0.89,
                        'label_ar': 'مشي وحوار عمق ذهبي (عنوان خلف المتحدث)',
                    },
                    'saved_pack': saved_pack_info,
                    'clone_blueprint': {
                        'archetype': 'walktalk-gold-depth',
                        'style_pack': 'walktalk-gold-depth',
                        'fallback_builtin_pack': 'walktalk-gold-depth',
                        'caption_theme': 'chest_whisper',
                        'caption_safe_y_pct': 63.0,
                        'camera_mode': 'pullOut',
                        'camera_scale': 1.05,
                        'transition_mix': {'primary': 'lightLeak', 'secondary': 'whipLeft'},
                        'target_asl_sec': 2.6,
                        'j_cut_ms': 200.0,
                        'pacing_profile': 'editorial',
                        'auto_velocity_sfx': True,
                        'depth_hook_enabled': True,
                        'head_gap_kashida': True,
                        'sfx_presets': ['whoosh_soft', 'tick_muted'],
                        'film_finish': {'grainOpacity': 0.12, 'halationOpacity': 0.18, 'vignetteStrength': 0.18},
                    },
                    'summary_ar': 'فيديو مرجعي بإيقاع مشي وحوار متزن (2.6 ثانية/لقطة) مع عنوان خلف المتحدث.',
                    'analysis_path': str(ref_dir / 'analysis.json'),
                    'cuts_count': 6,
                    'asl_sec': 2.6,
                    'hook_strip_path': str(hook_png),
                    'contact_sheet_path': str(contact_png),
                    'hook_strip_url': f'/ref-gateway/{ref_id}/hook_strip.png',
                    'contact_sheet_url': f'/ref-gateway/{ref_id}/contact_sheet.png',
                    'style_pack_id': pack_slug if saved_pack_info else 'walktalk-gold-depth',
                }
                (ref_dir / 'analysis.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
                return self._send({'ok': True, **report})

            if path == '/api/reference-gateway/apply':
                # Strictly enforce all 4 conflict tokens matching live server.py
                if payload.get('work_id') is not None and payload.get('work_id') != state.wid:
                    return self._send({'error': 'work_id mismatch'}, 409)
                if payload.get('memory_revision') != state.memory_revision:
                    return self._send({'error': 'stale memory_revision'}, 409)
                if payload.get('base_fingerprint') != state.base_fp:
                    return self._send({'error': 'stale base_fingerprint'}, 409)
                asset_fps = payload.get('asset_fingerprints')
                expected_fps = {'asset_a': 'src_fp_a', 'asset_b': 'src_fp_b'}
                asset_ids = payload.get('asset_ids') or []
                if not isinstance(asset_fps, dict):
                    return self._send({'error': 'missing asset_fingerprints'}, 400)
                for aid in asset_ids:
                    if asset_fps.get(aid) != expected_fps.get(aid):
                        return self._send({'error': f'stale asset_fingerprint for {aid}'}, 409)

                # Hydrate user project transcripts & compile via real reference_gateway.apply_reference_to_project
                proj_with_tr = dict(state.project)
                proj_with_tr['video_analyses'] = {'asset_a': {'transcript': state.transcript_a}}
                ref_id = payload.get('ref_id')
                if ref_id:
                    applied = reference_gateway.apply_reference_to_project(
                        ref_id,
                        proj_with_tr,
                        asset_ids,
                        data_dir=state.data_dir,
                        aspect=payload.get('aspect', '9:16'),
                        existing_work=state.project if payload.get('work_id') else None,
                        custom_headline=payload.get('custom_headline'),
                        custom_kicker=payload.get('custom_kicker'),
                    )
                else:
                    return self._send({'error': 'ref_id required in mock'}, 400)

                state.base_fp = 'fp_after_ref_apply_0004'
                work_out = applied['work']
                work_out['work_id'] = payload.get('work_id') or state.wid
                state.project['timeline'] = work_out['timeline']
                state.project['layers'] = work_out['layers']
                state.project['caption_track'] = work_out['caption_track']
                state.project['audio_tracks'] = work_out['audio_tracks']
                state.project['style_pack'] = work_out['style_pack']
                return self._send({
                    'ok': True,
                    'ref_id': applied['ref_id'],
                    'work_id': work_out['work_id'],
                    'style_pack': applied['style_pack'],
                    'work': work_out,
                    'warnings': applied.get('warnings', []),
                    'compiled_ms': applied.get('compile_ms', 1.5),
                    'edit_fingerprint': state.base_fp,
                    'base_fingerprint': state.base_fp,
                    'grounding': applied['grounding'],
                    'review_url': f'/review/{state.pid}/{work_out["work_id"]}',
                })

            return self._send({'error': 'unknown endpoint'}, 404)

    return Handler


class LoopbackSafetyTests(unittest.TestCase):
    def test_rejects_non_loopback_urls(self) -> None:
        bad_urls = [
            'http://example.com:8794',
            'https://127.0.0.1:8794',
            'http://192.168.1.25:8794',
            'http://0.0.0.0:8794',
            'http://user:pass@127.0.0.1:8794',
            'http://127.0.0.1:8794/api',
            'http://127.0.0.1:8794?foo=bar',
            'file:///etc/passwd',
            '',
        ]
        for url in bad_urls:
            with self.subTest(url=url):
                with self.assertRaises(ValueError):
                    mcp_server.validate_loopback_url(url)
                with self.assertRaises(ValueError):
                    mcp_server.SadeqStudioMCPServer(base_url=url)

    def test_accepts_valid_loopback_urls(self) -> None:
        for url in ('http://127.0.0.1:8794', 'http://localhost:8794/', 'http://[::1]:8794'):
            self.assertEqual(mcp_server.validate_loopback_url(url), url.rstrip('/'))

    def test_cli_exits_nonzero_on_non_loopback(self) -> None:
        proc = subprocess.run(
            [sys.executable, str(REPO_ROOT / 'mcp_server.py'), '--url', 'http://192.168.1.10:8794'],
            capture_output=True,
            text=True,
            timeout=10,
        )
        self.assertEqual(proc.returncode, 2)
        self.assertIn('Refusing non-loopback', proc.stderr)


class MCPStdioRoundTripTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.state = _MockStudioState(Path(self.tmp.name))
        self.httpd = ThreadingHTTPServer(('127.0.0.1', 0), _make_mock_handler(self.state))
        self.port = self.httpd.server_port
        self.base_url = f'http://127.0.0.1:{self.port}'
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=5)
        self.tmp.cleanup()

    def _run_stdio_session(self, messages: list[dict]) -> list[dict]:
        """Run actual `python3 mcp_server.py` subprocess over stdin/stdout (NDJSON)."""
        payload = '\n'.join(json.dumps(m, ensure_ascii=False) for m in messages) + '\n'
        env = {**os.environ, 'SADEQ_DATA_DIR': str(self.state.data_dir)}
        proc = subprocess.run(
            [sys.executable, str(REPO_ROOT / 'mcp_server.py'), '--url', self.base_url],
            input=payload,
            capture_output=True,
            text=True,
            env=env,
            timeout=30,
        )
        self.assertEqual(proc.returncode, 0, msg=f'stderr={proc.stderr}')
        lines = [line for line in proc.stdout.splitlines() if line.strip()]
        return [json.loads(line) for line in lines]

    def _parse_tool_result(self, rpc_resp: dict) -> dict:
        self.assertIn('result', rpc_resp, msg=f'Unexpected RPC error: {rpc_resp}')
        content = rpc_resp['result']['content']
        self.assertEqual(content[0]['type'], 'text')
        return json.loads(content[0]['text'])

    def test_full_mcp_stdio_workflow_all_17_tools(self) -> None:
        valid_spec = {
            'schema_version': 'sadeq.edit_spec.v1',
            'style_pack': 'studio-wall-depth',
            'aspect': '9:16',
            'renderer': 'hybrid',
            'clips': [
                {'id': 'c1', 'asset': 'asset_a', 'start': 1.0, 'end': 6.0},
                {'id': 'c2', 'asset': 'asset_a', 'start': 8.0, 'end': 13.0, 'j_cut_ms': 200},
            ],
            'captions': {'enabled': True, 'source': 'aligned_transcript', 'y': 63, 'emphasis_words': ['80%']},
            'beats': [
                {'id': 'hook', 'macro': 'depth_hook_title', 'at': 0.1, 'duration': 2.4, 'headline': 'تصميم سريع'},
                {'id': 'kpi1', 'macro': 'glass_stat_card', 'at': 3.5, 'duration': 2.5, 'value': '80%', 'label': 'وقت أقل'},
            ],
        }
        invalid_spec = {
            'schema_version': 'sadeq.edit_spec.v1',
            'style_pack': 'unknown-pack',
            'clips': [{'id': 'c1', 'asset': 'asset_a', 'start': 5.0, 'end': 2.0}],
            'captions': {'source': 'aligned_transcript', 'phrases': [{'text': 'fake'}]},
        }

        # Pass 1: handshake + discovery + validation + compile
        batch1 = [
            {'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {'protocolVersion': '2025-03-26'}},
            {'jsonrpc': '2.0', 'method': 'notifications/initialized'},
            {'jsonrpc': '2.0', 'id': 2, 'method': 'ping'},
            {'jsonrpc': '2.0', 'id': 3, 'method': 'tools/list'},
            {'jsonrpc': '2.0', 'id': 4, 'method': 'tools/call', 'params': {'name': 'list_projects', 'arguments': {}}},
            {'jsonrpc': '2.0', 'id': 5, 'method': 'tools/call', 'params': {'name': 'search_media', 'arguments': {'project_id': self.state.pid, 'query': 'مونتاج'}}},
            {'jsonrpc': '2.0', 'id': 6, 'method': 'tools/call', 'params': {'name': 'get_work_context', 'arguments': {'project_id': self.state.pid, 'asset_ids': ['asset_a']}}},
            {'jsonrpc': '2.0', 'id': 7, 'method': 'tools/call', 'params': {'name': 'list_style_packs', 'arguments': {'project_id': self.state.pid}}},
            {'jsonrpc': '2.0', 'id': 8, 'method': 'tools/call', 'params': {'name': 'list_fonts', 'arguments': {'arabic_only': True}}},
            {'jsonrpc': '2.0', 'id': 9, 'method': 'tools/call', 'params': {'name': 'validate_spec', 'arguments': {'project_id': self.state.pid, 'spec': invalid_spec}}},
            {'jsonrpc': '2.0', 'id': 10, 'method': 'tools/call', 'params': {'name': 'validate_spec', 'arguments': {'project_id': self.state.pid, 'spec': valid_spec}}},
            {
                'jsonrpc': '2.0', 'id': 11, 'method': 'tools/call',
                'params': {
                    'name': 'compile_edit_spec',
                    'arguments': {
                        'project_id': self.state.pid,
                        'work_id': self.state.wid,
                        'spec': valid_spec,
                        'memory_revision': self.state.memory_revision,
                        'base_fingerprint': self.state.base_fp,
                        'asset_fingerprints': {'asset_a': 'src_fp_a'},
                    },
                },
            },
        ]
        resps1 = self._run_stdio_session(batch1)
        # notifications/initialized produces no response -> 11 responses
        self.assertEqual(len(resps1), 11)
        by_id = {r['id']: r for r in resps1}

        # initialize & ping
        self.assertEqual(by_id[1]['result']['protocolVersion'], '2025-03-26')
        self.assertEqual(by_id[1]['result']['serverInfo']['name'], 'sadeq-studio')
        self.assertEqual(by_id[2]['result'], {})

        # tools/list exposes all 36 typed tools & requires conflict tokens on patch_beat and apply_reference_style
        tools_by_name = {t['name']: t for t in by_id[3]['result']['tools']}
        tool_names = [t['name'] for t in by_id[3]['result']['tools']]
        expected_tools = [
            'list_projects', 'search_media', 'get_work_context', 'list_style_packs',
            'list_fonts', 'validate_spec', 'compile_edit_spec', 'patch_beat',
            'render_preflight_sheet', 'generate_vision_matte', 'export_work', 'export_otio',
            'get_review_notes', 'resolve_review_notes', 'extract_style_pack',
            'qa_check_export', 'audit_transcript',
            'elevenlabs_status', 'elevenlabs_list_voices',
            'elevenlabs_generate_voiceover', 'elevenlabs_generate_sfx',
            'analyze_reference_link', 'apply_reference_style',
            'verify_reference_parity',
            'list_all_videos', 'set_work_status',
            'search_sfx_library', 'audit_audio_with_ears',
            'curate_style_pack', 'export_premiere_bundle', 'list_3d_glb_library',
            'track_planar_surface', 'render_bezier_speedramp',
            'correct_iraqi_transcript', 'generate_abc_hooks', 'record_campaign_outcome',
            'turbo_batch_pipeline',
        ]
        self.assertEqual(tool_names, expected_tools)
        self.assertEqual(len(tool_names), 37)
        self.assertTrue(
            {'work_id', 'memory_revision', 'base_fingerprint', 'asset_fingerprints'}.issubset(
                set(tools_by_name['patch_beat']['inputSchema']['required'])
            )
        )
        self.assertTrue(
            {'project_id', 'asset_ids', 'memory_revision', 'base_fingerprint', 'asset_fingerprints'}.issubset(
                set(tools_by_name['apply_reference_style']['inputSchema']['required'])
            )
        )
        self.assertIn('12 built-in', tools_by_name['list_style_packs']['description'])
        self.assertIn('realestate-speedramp', tools_by_name['list_style_packs']['description'])

        # list_projects & search_media
        lp = self._parse_tool_result(by_id[4])
        self.assertEqual(lp['count'], 1)
        sm = self._parse_tool_result(by_id[5])
        self.assertEqual(sm['results'][0]['asset_id'], 'asset_a')

        # get_work_context: 4 conflict tokens + prosody + nested analysis.summary + safe zones
        ctx = self._parse_tool_result(by_id[6])
        self.assertEqual(ctx['conflict_tokens']['work_id'], self.state.wid)
        self.assertEqual(ctx['conflict_tokens']['memory_revision'], self.state.memory_revision)
        self.assertEqual(ctx['conflict_tokens']['base_fingerprint'], 'fp_initial_0001')
        self.assertEqual(ctx['conflict_tokens']['asset_fingerprints'], {'asset_a': 'src_fp_a'})
        self.assertEqual(ctx['assets_evidence'][0]['summary'], 'متحدث يشرح ميزة المونتاج السريع')
        self.assertIn('**80%**', ctx['assets_evidence'][0]['prosody_transcript'])
        self.assertEqual(ctx['assets_evidence'][0]['face_safe_zones']['chest_caption_safe_zone']['y_min_pct'], 56.0)

        # list_style_packs (all 12 built-in packs tailored to project brand color #E8A838)
        packs = self._parse_tool_result(by_id[7])
        self.assertEqual(len(packs['style_packs']), 12)
        pack_ids = {p['id'] for p in packs['style_packs']}
        self.assertTrue({
            'hairline-editorial', 'documentary-depth', 'device-showcase',
            'realestate-speedramp', 'walktalk-gold-depth', 'luxury-serif-authority',
        }.issubset(pack_ids))
        self.assertEqual(packs['style_packs'][0]['palette']['primary_accent'], '#E8A838')

        # list_fonts (arabic_only filter)
        fonts = self._parse_tool_result(by_id[8])
        self.assertEqual([f['family'] for f in fonts['fonts']], ['Alexandria', 'Noto Kufi Arabic'])

        # validate_spec invalid -> pinpointed errors without crashing
        val_bad = self._parse_tool_result(by_id[9])
        self.assertFalse(val_bad['ok'])
        fields = {e['field'] for e in val_bad['errors']}
        self.assertIn('style_pack', fields)
        self.assertIn('clips.end', fields)
        self.assertIn('captions.phrases', fields)

        # validate_spec valid -> ok
        val_ok = self._parse_tool_result(by_id[10])
        self.assertTrue(val_ok['ok'])
        self.assertTrue(val_ok['dry_run'])

        # compile_edit_spec -> preserves locked layer, all 4 conflict tokens, & updates base_fingerprint
        comp = self._parse_tool_result(by_id[11])
        self.assertTrue(comp['ok'])
        self.assertIn(f'/?project={self.state.pid}&work={self.state.wid}', comp['editor_url'])
        layer_ids = {l['id'] for l in comp['work']['layers']}
        self.assertIn('locked01', layer_ids)
        self.assertEqual(comp['work']['work_id'], self.state.wid)
        self.assertEqual(comp['work']['memory_revision'], self.state.memory_revision)
        self.assertEqual(comp['work']['base_fingerprint'], 'fp_initial_0001')
        self.assertEqual(comp['work']['asset_fingerprints'], {'asset_a': 'src_fp_a'})
        new_fp = comp['base_fingerprint']
        self.assertEqual(new_fp, 'fp_after_compile_0002')
        self.assertEqual(comp['edit_fingerprint'], 'fp_after_compile_0002')

        # Pass 2: patch_beat (all 4 conflict tokens) + preflight + vision_matte + export_work(wait=True) + export_otio
        batch2 = [
            {
                'jsonrpc': '2.0', 'id': 12, 'method': 'tools/call',
                'params': {
                    'name': 'patch_beat',
                    'arguments': {
                        'project_id': self.state.pid,
                        'work_id': self.state.wid,
                        'beat_id': 'hook',
                        'changes': {'delay': 0.4, 'headline': 'عنوان محدث'},
                        'memory_revision': self.state.memory_revision,
                        'base_fingerprint': new_fp,
                        'asset_fingerprints': {'asset_a': 'src_fp_a'},
                    },
                },
            },
            {
                'jsonrpc': '2.0', 'id': 13, 'method': 'tools/call',
                'params': {
                    'name': 'render_preflight_sheet',
                    'arguments': {'project_id': self.state.pid, 'work_id': self.state.wid},
                },
            },
            {
                'jsonrpc': '2.0', 'id': 14, 'method': 'tools/call',
                'params': {
                    'name': 'generate_vision_matte',
                    'arguments': {'project_id': self.state.pid, 'asset_id': 'asset_a', 'quality': 'balanced'},
                },
            },
            {
                'jsonrpc': '2.0', 'id': 15, 'method': 'tools/call',
                'params': {
                    'name': 'export_work',
                    'arguments': {
                        'project_id': self.state.pid,
                        'work_id': self.state.wid,
                        'renderer': 'hybrid',
                        'wait': True,
                        'poll_interval_sec': 0.05,
                        'timeout_sec': 10.0,
                    },
                },
            },
            {
                'jsonrpc': '2.0', 'id': 16, 'method': 'tools/call',
                'params': {
                    'name': 'export_otio',
                    'arguments': {'project_id': self.state.pid, 'work_id': self.state.wid, 'filename': 'resolve_handoff.otio'},
                },
            },
        ]
        resps2 = self._run_stdio_session(batch2)
        by_id2 = {r['id']: r for r in resps2}

        patched = self._parse_tool_result(by_id2[12])
        self.assertTrue(patched['ok'])
        self.assertEqual(patched['base_fingerprint'], 'fp_after_patch_0003')
        self.assertEqual(patched['edit_fingerprint'], 'fp_after_patch_0003')
        hook_layer = next(l for l in patched['work']['layers'] if l.get('sourceMacroId') == 'hook')
        self.assertEqual(hook_layer['text'], 'عنوان محدث')
        self.assertAlmostEqual(hook_layer['start'], 0.5, places=2)

        preflight = self._parse_tool_result(by_id2[13])
        self.assertTrue(preflight['ok'])
        self.assertTrue(Path(preflight['path']).is_file())

        matte = self._parse_tool_result(by_id2[14])
        self.assertTrue(matte['ok'])
        self.assertTrue(Path(matte['matte_path']).is_file())

        exported = self._parse_tool_result(by_id2[15])
        self.assertTrue(exported['ok'])
        self.assertTrue(exported['completed'])
        self.assertEqual(exported['renderer'], 'hybrid')
        self.assertEqual(exported['export']['engine'], 'hybrid')
        self.assertTrue(Path(exported['export']['path']).is_file())
        self.assertEqual(exported['review_url'], f'{self.base_url}/review/{self.state.pid}/{self.state.wid}')
        self.assertEqual(exported['qa']['status'], 'pass')
        self.assertTrue(exported['qa']['passed'])

        otio_res = self._parse_tool_result(by_id2[16])
        self.assertTrue(otio_res['ok'])
        otio_path = Path(otio_res['path'])
        self.assertTrue(otio_path.is_file())
        self.assertTrue(str(otio_path).startswith(str((self.state.data_dir / self.state.pid / 'exports').resolve())))
        otio_doc = json.loads(otio_path.read_text(encoding='utf-8'))
        self.assertTrue(otio_export.validate_otio(otio_doc)['ok'])

        # Pass 3: 5 new Wave 3 tools over real stdio JSON-RPC
        batch3 = [
            {
                'jsonrpc': '2.0', 'id': 17, 'method': 'tools/call',
                'params': {
                    'name': 'get_review_notes',
                    'arguments': {'project_id': self.state.pid, 'work_id': self.state.wid, 'status': 'open'},
                },
            },
            {
                'jsonrpc': '2.0', 'id': 18, 'method': 'tools/call',
                'params': {
                    'name': 'get_review_notes',
                    'arguments': {'project_id': self.state.pid, 'work_id': self.state.wid, 'status': 'all'},
                },
            },
            {
                'jsonrpc': '2.0', 'id': 19, 'method': 'tools/call',
                'params': {
                    'name': 'resolve_review_notes',
                    'arguments': {
                        'project_id': self.state.pid,
                        'work_id': self.state.wid,
                        'note_ids': [self.state.note_open['id']],
                        'resolution': 'تم تأخير عنوان الهوك 0.3 ثانية وتوضيح الرقم',
                    },
                },
            },
            {
                'jsonrpc': '2.0', 'id': 20, 'method': 'tools/call',
                'params': {
                    'name': 'resolve_review_notes',
                    'arguments': {
                        'project_id': self.state.pid,
                        'work_id': self.state.wid,
                        'note_ids': [self.state.note_open['id']],
                        'reopen': True,
                    },
                },
            },
            {
                'jsonrpc': '2.0', 'id': 21, 'method': 'tools/call',
                'params': {
                    'name': 'extract_style_pack',
                    'arguments': {
                        'name': 'ستايل فخامة بغداد',
                        'project_id': self.state.pid,
                        'asset_id': 'asset_a',
                        'pack_id': 'baghdad-ref',
                        'respect_brand_memory': True,
                    },
                },
            },
            {
                'jsonrpc': '2.0', 'id': 22, 'method': 'tools/call',
                'params': {
                    'name': 'qa_check_export',
                    'arguments': {
                        'project_id': self.state.pid,
                        'work_id': self.state.wid,
                        'export_version': 'v_test',
                    },
                },
            },
            {
                'jsonrpc': '2.0', 'id': 23, 'method': 'tools/call',
                'params': {
                    'name': 'audit_transcript',
                    'arguments': {'project_id': self.state.pid, 'asset_id': 'asset_a'},
                },
            },
        ]
        resps3 = self._run_stdio_session(batch3)
        by_id3 = {r['id']: r for r in resps3}

        # 13. get_review_notes (open & all)
        rev_open = self._parse_tool_result(by_id3[17])
        self.assertTrue(rev_open['ok'])
        self.assertEqual(rev_open['open_count'], 1)
        self.assertEqual(rev_open['resolved_count'], 1)
        self.assertEqual(rev_open['total_count'], 2)
        self.assertEqual(len(rev_open['notes']), 1)
        self.assertEqual(rev_open['notes'][0]['id'], self.state.note_open['id'])
        self.assertEqual(rev_open['notes'][0]['context']['clip_id'], 'c1')
        self.assertIsNotNone(rev_open['notes'][0]['context']['caption_phrase'])
        self.assertFalse(rev_open['approved'])
        self.assertEqual(rev_open['review_url'], f'{self.base_url}/review/{self.state.pid}/{self.state.wid}')
        self.assertIn('prompt_ar', rev_open['agent_brief'])

        rev_all = self._parse_tool_result(by_id3[18])
        self.assertEqual(len(rev_all['notes']), 2)

        # 14. resolve_review_notes (resolve + reopen)
        resolved = self._parse_tool_result(by_id3[19])
        self.assertTrue(resolved['ok'])
        self.assertEqual(resolved['status'], 'resolved')
        self.assertEqual(resolved['agent_brief']['open_count'], 0)
        self.assertEqual(resolved['review_url'], f'{self.base_url}/review/{self.state.pid}/{self.state.wid}')

        reopened = self._parse_tool_result(by_id3[20])
        self.assertTrue(reopened['ok'])
        self.assertTrue(reopened['reopen'])
        self.assertEqual(reopened['status'], 'open')
        self.assertEqual(reopened['agent_brief']['open_count'], 1)

        # 15. extract_style_pack
        extracted = self._parse_tool_result(by_id3[21])
        self.assertTrue(extracted['ok'])
        self.assertEqual(extracted['pack_id'], 'custom-baghdad-ref')
        self.assertEqual(extracted['pack']['origin'], 'extracted_reference')
        self.assertTrue(extracted['pack']['respect_brand_memory'])
        self.assertTrue(Path(extracted['contact_sheet_path']).is_file())
        self.assertEqual(extracted['metrics']['mood'], 'dark_luxury')

        # 16. qa_check_export
        qa_res = self._parse_tool_result(by_id3[22])
        self.assertTrue(qa_res['ok'])
        self.assertEqual(qa_res['qa']['status'], 'pass')
        check_names = [c['name'] for c in qa_res['qa']['checks']]
        self.assertEqual(
            check_names,
            ['stream_metadata', 'black_frames', 'frozen_frames', 'audio_loudness', 'color_fidelity'],
        )
        self.assertEqual(qa_res['review_url'], f'{self.base_url}/review/{self.state.pid}/{self.state.wid}')

        # 17. audit_transcript (real export_qa.audit_transcript_quality catches boilerplate + collapsed words!)
        audit_res = self._parse_tool_result(by_id3[23])
        self.assertTrue(audit_res['ok'])
        self.assertEqual(audit_res['audit']['status'], 'fail')
        issue_types = {i['type'] for i in audit_res['audit']['issues']}
        self.assertIn('hallucination_boilerplate', issue_types)
        self.assertIn('collapsed_word_timestamps', issue_types)

        # Source media strictly untouched!
        self.assertEqual(hashlib.sha256(self.state.src_a.read_bytes()).hexdigest(), self.state.src_a_sha)
        self.assertEqual(hashlib.sha256(self.state.src_b.read_bytes()).hexdigest(), self.state.src_b_sha)
        self.assertEqual(sorted(p.name for p in self.state.source_dir.iterdir()), ['product_broll.mp4', 'speaker_take.mp4'])

    def test_reference_gateway_mcp_tools_round_trip_and_conflict_enforcement(self) -> None:
        # 1. analyze_reference_link -> returns all 7 layers + local hook_strip_path & contact_sheet_path
        batch_analyze = [
            {
                'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call',
                'params': {
                    'name': 'analyze_reference_link',
                    'arguments': {
                        'url': 'https://www.pinterest.com/pin/1234567890/',
                        'name': 'ستايل مشي وحوار مرجعي',
                        'pack_id': 'pin-walktalk',
                        'run_ocr': True,
                        'run_audio_dsp': True,
                        'run_asr': False,
                        'save_style_pack': True,
                        'respect_brand_memory': True,
                    },
                },
            },
            # Validation errors on analyze_reference_link
            {
                'jsonrpc': '2.0', 'id': 2, 'method': 'tools/call',
                'params': {'name': 'analyze_reference_link', 'arguments': {'name': 'no source'}},
            },
            {
                'jsonrpc': '2.0', 'id': 3, 'method': 'tools/call',
                'params': {'name': 'analyze_reference_link', 'arguments': {'asset_id': 'asset_a'}},
            },
        ]
        resps_a = {r['id']: r for r in self._run_stdio_session(batch_analyze)}
        self.assertFalse(resps_a[1]['result']['isError'], msg=resps_a[1])
        analyzed = self._parse_tool_result(resps_a[1])
        self.assertTrue(analyzed['ok'])
        self.assertEqual(analyzed['ref_id'], 'ref_mock_pin01')
        self.assertTrue(Path(analyzed['hook_strip_path']).is_file())
        self.assertTrue(Path(analyzed['contact_sheet_path']).is_file())
        self.assertEqual(analyzed['hook_strip_full_url'], f'{self.base_url}/ref-gateway/ref_mock_pin01/hook_strip.png')
        self.assertEqual(analyzed['contact_sheet_full_url'], f'{self.base_url}/ref-gateway/ref_mock_pin01/contact_sheet.png')
        for layer_key in ('video', 'pacing', 'color', 'visuals', 'ocr', 'audio', 'speech', 'archetype', 'saved_pack', 'clone_blueprint', 'summary_ar'):
            self.assertIn(layer_key, analyzed)
        self.assertEqual(analyzed['pack_id'], 'custom-pin-walktalk')
        self.assertEqual(analyzed['style_pack_id'], 'custom-pin-walktalk')

        for bad_id in (2, 3):
            self.assertTrue(resps_a[bad_id]['result']['isError'])
            self.assertFalse(self._parse_tool_result(resps_a[bad_id])['ok'])

        # 2. apply_reference_style -> enforces all 4 conflict tokens, preserves locked layers & brand palette,
        #    mirrors base_fingerprint <-> edit_fingerprint, and NEVER copies reference speech/text!
        batch_apply = [
            # 2a. Stale base_fingerprint -> 409 error
            {
                'jsonrpc': '2.0', 'id': 10, 'method': 'tools/call',
                'params': {
                    'name': 'apply_reference_style',
                    'arguments': {
                        'project_id': self.state.pid,
                        'ref_id': 'ref_mock_pin01',
                        'asset_ids': ['asset_a'],
                        'work_id': self.state.wid,
                        'memory_revision': self.state.memory_revision,
                        'base_fingerprint': 'fp_stale_9999',
                        'asset_fingerprints': {'asset_a': 'src_fp_a'},
                    },
                },
            },
            # 2b. Stale memory_revision -> 409 error
            {
                'jsonrpc': '2.0', 'id': 11, 'method': 'tools/call',
                'params': {
                    'name': 'apply_reference_style',
                    'arguments': {
                        'project_id': self.state.pid,
                        'ref_id': 'ref_mock_pin01',
                        'asset_ids': ['asset_a'],
                        'work_id': self.state.wid,
                        'memory_revision': 999,
                        'base_fingerprint': self.state.base_fp,
                        'asset_fingerprints': {'asset_a': 'src_fp_a'},
                    },
                },
            },
            # 2c. Mismatched work_id -> 409 error
            {
                'jsonrpc': '2.0', 'id': 12, 'method': 'tools/call',
                'params': {
                    'name': 'apply_reference_style',
                    'arguments': {
                        'project_id': self.state.pid,
                        'ref_id': 'ref_mock_pin01',
                        'asset_ids': ['asset_a'],
                        'work_id': 'wrong_work_id',
                        'memory_revision': self.state.memory_revision,
                        'base_fingerprint': self.state.base_fp,
                        'asset_fingerprints': {'asset_a': 'src_fp_a'},
                    },
                },
            },
            # 2d. Stale asset_fingerprints -> 409 error
            {
                'jsonrpc': '2.0', 'id': 13, 'method': 'tools/call',
                'params': {
                    'name': 'apply_reference_style',
                    'arguments': {
                        'project_id': self.state.pid,
                        'ref_id': 'ref_mock_pin01',
                        'asset_ids': ['asset_a'],
                        'work_id': self.state.wid,
                        'memory_revision': self.state.memory_revision,
                        'base_fingerprint': self.state.base_fp,
                        'asset_fingerprints': {'asset_a': 'wrong_src_fp'},
                    },
                },
            },
            # 2e. Client-side validation: missing ref_id & style_pack
            {
                'jsonrpc': '2.0', 'id': 14, 'method': 'tools/call',
                'params': {
                    'name': 'apply_reference_style',
                    'arguments': {
                        'project_id': self.state.pid,
                        'asset_ids': ['asset_a'],
                        'memory_revision': self.state.memory_revision,
                        'base_fingerprint': self.state.base_fp,
                        'asset_fingerprints': {'asset_a': 'src_fp_a'},
                    },
                },
            },
            # 2f. Valid apply_reference_style with all 4 fresh conflict tokens!
            {
                'jsonrpc': '2.0', 'id': 15, 'method': 'tools/call',
                'params': {
                    'name': 'apply_reference_style',
                    'arguments': {
                        'project_id': self.state.pid,
                        'ref_id': 'ref_mock_pin01',
                        'asset_ids': ['asset_a'],
                        'work_id': self.state.wid,
                        'memory_revision': self.state.memory_revision,
                        'base_fingerprint': self.state.base_fp,
                        'asset_fingerprints': {'asset_a': 'src_fp_a'},
                        'aspect': '9:16',
                        'custom_headline': 'فرق حقيقي بالمونتاج',
                        'custom_kicker': 'بغداد',
                    },
                },
            },
        ]
        resps_apply = {r['id']: r for r in self._run_stdio_session(batch_apply)}

        for conflict_id in (10, 11, 12, 13):
            self.assertTrue(resps_apply[conflict_id]['result']['isError'], msg=f'id={conflict_id} should reject conflict')
            err_body = self._parse_tool_result(resps_apply[conflict_id])
            self.assertFalse(err_body['ok'])
            self.assertEqual(err_body['status'], 409)

        self.assertTrue(resps_apply[14]['result']['isError'])
        self.assertFalse(self._parse_tool_result(resps_apply[14])['ok'])

        self.assertFalse(resps_apply[15]['result']['isError'], msg=resps_apply[15])
        applied = self._parse_tool_result(resps_apply[15])
        self.assertTrue(applied['ok'])
        self.assertEqual(applied['ref_id'], 'ref_mock_pin01')
        self.assertEqual(applied['style_pack'], 'walktalk-gold-depth')
        # Mirrors base_fingerprint <-> edit_fingerprint
        self.assertEqual(applied['base_fingerprint'], 'fp_after_ref_apply_0004')
        self.assertEqual(applied['edit_fingerprint'], 'fp_after_ref_apply_0004')
        self.assertEqual(applied['editor_url'], f'{self.base_url}/?project={self.state.pid}&work={self.state.wid}')
        self.assertEqual(applied['review_url'], f'{self.base_url}/review/{self.state.pid}/{self.state.wid}')
        # Preserves manual locked: true layer
        layer_ids = {layer['id'] for layer in applied['work']['layers']}
        self.assertIn('locked01', layer_ids)
        # Strict grounding & brand memory precedence (zero reference speech/text leaked!)
        self.assertFalse(applied['grounding']['reference_speech_copied'])
        self.assertFalse(applied['grounding']['reference_footage_copied'])
        self.assertEqual(applied['grounding']['brand_palette_source'], 'project_memory')
        serialized_work = json.dumps(applied['work'], ensure_ascii=False)
        self.assertNotIn('REFERENCE ONLY', serialized_work)
        self.assertIn('فرق حقيقي بالمونتاج', serialized_work)

    def test_mcp_data_dir_resolution_precedence(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            rt_json = root / 'runtime.json'
            rt_root = root / 'rt_root'
            rt_data = root / 'decoupled_live_data'
            env_data = root / 'env_data'
            explicit_data = root / 'explicit_data'
            fallback_repo = root / 'repo_checkout'

            saved_env = os.environ.get('SADEQ_DATA_DIR')
            try:
                os.environ.pop('SADEQ_DATA_DIR', None)

                # 4. Fallback to ROOT/data when runtime.json does not exist
                self.assertEqual(
                    mcp_server.resolve_data_dir(runtime_json_path=rt_json, fallback_root=fallback_repo),
                    (fallback_repo / 'data').resolve(),
                )

                # 3. runtime.json["runtime_root"]/data when data_dir is absent
                rt_json.write_text(json.dumps({'runtime_root': str(rt_root)}), encoding='utf-8')
                self.assertEqual(
                    mcp_server.resolve_data_dir(runtime_json_path=rt_json, fallback_root=fallback_repo),
                    (rt_root / 'data').resolve(),
                )

                # 2. runtime.json["data_dir"] overrides runtime.json["runtime_root"]/data
                rt_json.write_text(
                    json.dumps({'runtime_root': str(rt_root), 'data_dir': str(rt_data)}),
                    encoding='utf-8',
                )
                srv = mcp_server.SadeqStudioMCPServer(base_url=self.base_url, runtime_json_path=rt_json)
                self.assertEqual(srv._resolve_data_dir(), rt_data.resolve())

                # 1. SADEQ_DATA_DIR env overrides runtime.json["data_dir"]
                os.environ['SADEQ_DATA_DIR'] = str(env_data)
                self.assertEqual(srv._resolve_data_dir(), env_data.resolve())

                # 0. Explicit data_dir argument overrides SADEQ_DATA_DIR env
                srv_explicit = mcp_server.SadeqStudioMCPServer(
                    base_url=self.base_url,
                    data_dir=explicit_data,
                    runtime_json_path=rt_json,
                )
                self.assertEqual(srv_explicit._resolve_data_dir(), explicit_data.resolve())
            finally:
                if saved_env is None:
                    os.environ.pop('SADEQ_DATA_DIR', None)
                else:
                    os.environ['SADEQ_DATA_DIR'] = saved_env

    def test_new_tools_validation_and_export_nowait_review_url(self) -> None:
        batch = [
            {
                'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call',
                'params': {
                    'name': 'export_work',
                    'arguments': {'project_id': self.state.pid, 'work_id': self.state.wid, 'wait': False},
                },
            },
            {
                'jsonrpc': '2.0', 'id': 2, 'method': 'tools/call',
                'params': {'name': 'extract_style_pack', 'arguments': {'name': 'missing source'}},
            },
            {
                'jsonrpc': '2.0', 'id': 3, 'method': 'tools/call',
                'params': {'name': 'extract_style_pack', 'arguments': {'name': 'missing pid', 'asset_id': 'asset_a'}},
            },
            {
                'jsonrpc': '2.0', 'id': 4, 'method': 'tools/call',
                'params': {'name': 'resolve_review_notes', 'arguments': {'project_id': self.state.pid, 'work_id': self.state.wid, 'note_ids': []}},
            },
            {
                'jsonrpc': '2.0', 'id': 5, 'method': 'tools/call',
                'params': {'name': 'get_review_notes', 'arguments': {'project_id': self.state.pid, 'work_id': self.state.wid, 'status': 'bogus'}},
            },
        ]
        resps = {r['id']: r for r in self._run_stdio_session(batch)}
        exp_nowait = self._parse_tool_result(resps[1])
        self.assertTrue(exp_nowait['ok'])
        self.assertTrue(exp_nowait['started'])
        self.assertEqual(exp_nowait['review_url'], f'{self.base_url}/review/{self.state.pid}/{self.state.wid}')

        for bad_id in (2, 3, 4, 5):
            self.assertTrue(resps[bad_id]['result']['isError'], msg=f'Expected error for id={bad_id}: {resps[bad_id]}')
            err_body = self._parse_tool_result(resps[bad_id])
            self.assertFalse(err_body['ok'])

    def test_content_length_framing_and_protocol_errors(self) -> None:
        server = mcp_server.SadeqStudioMCPServer(base_url=self.base_url, data_dir=self.state.data_dir)
        req1 = json.dumps({'jsonrpc': '2.0', 'id': 1, 'method': 'ping'}).encode('utf-8')
        req2 = json.dumps({'jsonrpc': '2.0', 'id': 2, 'method': 'unknown/method'}).encode('utf-8')
        req3 = json.dumps({'jsonrpc': '2.0', 'id': 3, 'method': 'tools/call', 'params': {'name': 'no_such_tool'}}).encode('utf-8')

        in_buf = io.BytesIO(
            f'Content-Length: {len(req1)}\r\n\r\n'.encode('ascii') + req1
            + f'Content-Length: {len(req2)}\r\n\r\n'.encode('ascii') + req2
            + f'Content-Length: {len(req3)}\r\n\r\n'.encode('ascii') + req3
        )
        out_buf = io.BytesIO()
        server.serve_stdio(in_buf, out_buf)

        out_buf.seek(0)
        parsed = []
        while True:
            hdr = out_buf.readline()
            if not hdr:
                break
            length = int(hdr.decode('ascii').split(':', 1)[1].strip())
            self.assertEqual(out_buf.readline(), b'\r\n')
            parsed.append(json.loads(out_buf.read(length).decode('utf-8')))

        self.assertEqual(len(parsed), 3)
        self.assertEqual(parsed[0]['result'], {})
        self.assertEqual(parsed[1]['error']['code'], -32601)
        self.assertEqual(parsed[2]['error']['code'], -32602)


class OTIOExportTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.state = _MockStudioState(Path(self.tmp.name))

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_full_otio_tracks_jl_cuts_markers_and_read_only_source(self) -> None:
        # Add a muted 3rd clip with speed ramp to exercise Gap.1 + LinearTimeWarp.1
        self.state.project['timeline'].append({
            'id': 'c3',
            'asset': 'asset_b',
            'start': 0.0,
            'end': 4.0,
            'speed': 2.0,
            'mute': True,
            'text': '',
            'motion': 'inherit',
            'textY': 63.0,
        })

        res = otio_export.export_work_to_otio(
            self.state.project,
            data_dir=self.state.data_dir,
            filename='full_check.otio',
        )
        self.assertTrue(res['ok'])
        out_path = Path(res['path'])
        self.assertEqual(out_path.parent, (self.state.data_dir / self.state.pid / 'exports').resolve())
        self.assertTrue(out_path.is_file())

        doc = json.loads(out_path.read_text(encoding='utf-8'))
        validation = otio_export.validate_otio(doc)
        self.assertTrue(validation['ok'], msg=f'OTIO validation errors: {validation["errors"]}')
        self.assertEqual(doc['OTIO_SCHEMA'], 'Timeline.1')
        self.assertEqual(doc['global_start_time']['rate'], 30.0)

        tracks = {t['metadata']['sadeq_studio']['track_id']: t for t in doc['tracks']['children']}
        self.assertEqual(set(tracks.keys()), {'V1', 'V2', 'A1', 'A2', 'A3', 'A4'})

        # V1: 3 clips + 1 lightLeak transition between c1 and c2 + LinearTimeWarp on c3
        v1_items = tracks['V1']['children']
        v1_clips = [c for c in v1_items if c['OTIO_SCHEMA'] == 'Clip.2']
        v1_trs = [c for c in v1_items if c['OTIO_SCHEMA'] == 'Transition.1']
        self.assertEqual(len(v1_clips), 3)
        self.assertEqual(len(v1_trs), 1)
        self.assertEqual(v1_trs[0]['name'], 'lightLeak')
        self.assertEqual(v1_clips[0]['metadata']['sadeq_studio']['camera']['mode'], 'punchIn')
        self.assertEqual(v1_clips[2]['effects'][0]['OTIO_SCHEMA'], 'LinearTimeWarp.1')
        self.assertEqual(v1_clips[2]['effects'][0]['time_scalar'], 2.0)
        # Clip durations at 30fps: c1=150f, c2=150f, c3=(120f / 2.0)=60f -> total 360f (12.0s)
        v1_total_f = sum(c['source_range']['duration']['value'] for c in v1_clips)
        self.assertEqual(v1_total_f, 360.0)

        # A1: J/L cut net shift between c1 (audioLagMs=200 -> +6f) and c2 (audioLeadMs=300 -> -9f) => net -3f (J-cut wins by 3f!)
        # c1 audio shrinks by 3f -> 147f; c2 starts 3f earlier in source (240-3=237) and lasts 153f; c3 is muted Gap.1 of 60f!
        a1_items = tracks['A1']['children']
        self.assertEqual(len(a1_items), 3)
        self.assertEqual(a1_items[0]['OTIO_SCHEMA'], 'Clip.2')
        self.assertEqual(a1_items[1]['OTIO_SCHEMA'], 'Clip.2')
        self.assertEqual(a1_items[2]['OTIO_SCHEMA'], 'Gap.1')
        self.assertEqual(a1_items[0]['source_range']['duration']['value'], 147.0)
        self.assertEqual(a1_items[1]['source_range']['start_time']['value'], 237.0)
        self.assertEqual(a1_items[1]['source_range']['duration']['value'], 153.0)
        self.assertEqual(a1_items[1]['metadata']['sadeq_studio']['appliedLeadFrames'], 3)
        self.assertEqual(a1_items[2]['source_range']['duration']['value'], 60.0)
        # Strict frame lock: sum(A1) == sum(V1) == 360f (zero audio drift!)
        a1_total_f = sum(c['source_range']['duration']['value'] for c in a1_items)
        self.assertEqual(a1_total_f, v1_total_f)

        # V2: Gap (60f for at=2.0s) + PiP Clip (75f for 2.5s)
        v2_items = tracks['V2']['children']
        self.assertEqual(v2_items[0]['OTIO_SCHEMA'], 'Gap.1')
        self.assertEqual(v2_items[0]['source_range']['duration']['value'], 60.0)
        self.assertEqual(v2_items[1]['OTIO_SCHEMA'], 'Clip.2')
        self.assertEqual(v2_items[1]['metadata']['sadeq_studio']['mode'], 'pip')
        self.assertIn('pipRect', v2_items[1]['metadata']['sadeq_studio'])

        # A2 Voiceover: Gap (30f for offset=1.0s) + Clip (120f for trim 0.5..4.5)
        a2_items = tracks['A2']['children']
        self.assertEqual(a2_items[0]['OTIO_SCHEMA'], 'Gap.1')
        self.assertEqual(a2_items[0]['source_range']['duration']['value'], 30.0)
        self.assertEqual(a2_items[1]['source_range']['start_time']['value'], 15.0)
        self.assertEqual(a2_items[1]['source_range']['duration']['value'], 120.0)

        # A3 Music Bed: Clip starting at 60f (2.0s) capped to 360f timeline length
        a3_items = tracks['A3']['children']
        self.assertEqual(len(a3_items), 1)
        self.assertEqual(a3_items[0]['source_range']['start_time']['value'], 60.0)
        self.assertEqual(a3_items[0]['source_range']['duration']['value'], 360.0)
        self.assertEqual(a3_items[0]['metadata']['sadeq_studio']['duckDb'], -16.0)

        # A4 SFX: 2 exact-frame track markers + 2 clips
        self.assertEqual(len(tracks['A4']['markers']), 2)
        a4_clips = [c for c in tracks['A4']['children'] if c['OTIO_SCHEMA'] == 'Clip.2']
        self.assertEqual(len(a4_clips), 2)

        # Stack Markers: caption phrase + beat macro + layers
        stack_markers = doc['tracks']['markers']
        kinds = {m['metadata']['sadeq_studio']['kind'] for m in stack_markers}
        self.assertIn('caption_phrase', kinds)
        self.assertIn('beat_macro', kinds)
        self.assertIn('layer', kinds)

        # Source media strictly read-only
        self.assertEqual(hashlib.sha256(self.state.src_a.read_bytes()).hexdigest(), self.state.src_a_sha)
        self.assertEqual(sorted(p.name for p in self.state.source_dir.iterdir()), ['product_broll.mp4', 'speaker_take.mp4'])

    def test_refuses_writing_outside_project_exports_dir(self) -> None:
        # Attempting to write next to source media must raise ValueError
        forbidden = self.state.source_dir / 'leak.otio'
        with self.assertRaises(ValueError):
            otio_export.export_work_to_otio(
                self.state.project,
                data_dir=self.state.data_dir,
                output_path=forbidden,
            )
        self.assertFalse(forbidden.exists())

        # Path traversal filename also rejected
        with self.assertRaises(ValueError):
            otio_export.export_work_to_otio(
                self.state.project,
                data_dir=self.state.data_dir,
                filename='../escape.otio',
            )

    def test_validate_otio_rejects_malformed_documents(self) -> None:
        self.assertFalse(otio_export.validate_otio({'OTIO_SCHEMA': 'Wrong.1'})['ok'])
        bad_doc = otio_export.build_otio_timeline(self.state.project, data_dir=self.state.data_dir)
        bad_doc['tracks']['children'][0]['children'][0]['source_range']['duration']['value'] = -5.0
        res = otio_export.validate_otio(bad_doc)
        self.assertFalse(res['ok'])
        self.assertTrue(any('duration.value' in e for e in res['errors']))


class SyncLocalSkillsTests(unittest.TestCase):
    def test_dry_run_and_apply_preserves_unrelated_and_runtime_json(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            src_skills = REPO_ROOT / 'skills'
            target_dir = root / 'user_skills'
            target_dir.mkdir()
            old_repo = root / 'old_checkout' / 'skills'
            old_repo.mkdir(parents=True)
            (old_repo / 'sadeq-studio').mkdir()

            # 1. Existing stale symlink -> should be updated
            os.symlink(str(old_repo / 'sadeq-studio'), str(target_dir / 'sadeq-studio'))
            # 2. Unrelated third-party skill -> MUST NEVER be touched or deleted
            unrelated = target_dir / 'unrelated-skill'
            unrelated.mkdir()
            (unrelated / 'SKILL.md').write_text('keep me', encoding='utf-8')
            # 3. Existing real (non-symlink) directory colliding with one skill name -> MUST be skipped safely
            real_collision = target_dir / 'voiceover'
            real_collision.mkdir()
            (real_collision / 'custom.txt').write_text('do not delete', encoding='utf-8')
            # 4. Existing runtime.json -> MUST stay untouched unless --update-runtime
            rt_json = root / 'runtime.json'
            orig_rt = json.dumps({'runtime_root': '/live/sadeq/data/home'}, indent=2)
            rt_json.write_text(orig_rt, encoding='utf-8')

            # Dry run via CLI (default mode)
            proc = subprocess.run(
                [
                    sys.executable,
                    str(REPO_ROOT / 'sync_local_skills.py'),
                    '--dry-run',
                    '--json',
                    '--source-dir', str(src_skills),
                    '--target-dir', str(target_dir),
                    '--runtime-json', str(rt_json),
                ],
                capture_output=True,
                text=True,
                timeout=15,
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr)
            dry_report = json.loads(proc.stdout)
            self.assertEqual(dry_report['mode'], 'dry_run')
            self.assertEqual(dry_report['counts']['updated'], 1)
            self.assertEqual(dry_report['counts']['skipped_non_symlink'], 1)
            self.assertGreaterEqual(dry_report['counts']['created'], 15)
            self.assertEqual(dry_report['runtime_json']['action'], 'untouched')
            # Verify dry-run wrote NOTHING
            self.assertEqual(os.readlink(target_dir / 'sadeq-studio'), str(old_repo / 'sadeq-studio'))
            self.assertFalse((target_dir / 'voice-reference-review').exists())
            self.assertEqual(rt_json.read_text(encoding='utf-8'), orig_rt)

            # Apply
            apply_report = sync_local_skills.sync_skills(
                source_dir=src_skills,
                target_dir=target_dir,
                apply=True,
                update_runtime=False,
                runtime_json_path=rt_json,
            )
            self.assertEqual(apply_report['mode'], 'apply')
            self.assertEqual(Path(os.readlink(target_dir / 'sadeq-studio')).resolve(), (src_skills / 'sadeq-studio').resolve())
            self.assertTrue((target_dir / 'voice-reference-review').is_symlink())
            self.assertEqual(
                Path(os.readlink(target_dir / 'voice-reference-review')).resolve(),
                (src_skills / 'voice-reference-review').resolve(),
            )
            # Unrelated skill, real directory collision, and runtime.json all strictly preserved!
            self.assertTrue((unrelated / 'SKILL.md').is_file())
            self.assertFalse((target_dir / 'voiceover').is_symlink())
            self.assertTrue((real_collision / 'custom.txt').is_file())
            self.assertEqual(rt_json.read_text(encoding='utf-8'), orig_rt)

            # Idempotent second apply
            second_report = sync_local_skills.sync_skills(
                source_dir=src_skills,
                target_dir=target_dir,
                apply=True,
                update_runtime=False,
                runtime_json_path=rt_json,
            )
            self.assertEqual(second_report['counts']['updated'], 0)
            self.assertEqual(second_report['counts']['created'], 0)
            self.assertEqual(second_report['counts']['skipped_non_symlink'], 1)
            self.assertEqual(second_report['counts']['unchanged'], second_report['total_workspace_skills'] - 1)

    def test_update_runtime_auto_preserves_live_data_dir_and_supports_override(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            src_skills = REPO_ROOT / 'skills'
            target_dir = root / 'user_skills'
            target_dir.mkdir()

            old_runtime = root / 'old_runtime_checkout'
            old_data = old_runtime / 'data'
            (old_data / 'abc123def456').mkdir(parents=True)
            (old_data / 'abc123def456' / 'project.json').write_text('{"id":"abc123def456"}', encoding='utf-8')

            new_runtime = root / 'new_runtime_checkout'
            (new_runtime / 'data').mkdir(parents=True)  # Empty data dir -> must NOT hide old live projects!

            rt_json = root / 'runtime.json'
            rt_json.write_text(json.dumps({'runtime_root': str(old_runtime)}, indent=2) + '\n', encoding='utf-8')

            # 1. Dry-run preview with --update-runtime reports automatic data_dir preservation without writing disk
            dry_proc = subprocess.run(
                [
                    sys.executable,
                    str(REPO_ROOT / 'sync_local_skills.py'),
                    '--dry-run',
                    '--update-runtime',
                    '--json',
                    '--source-dir', str(src_skills),
                    '--target-dir', str(target_dir),
                    '--runtime-json', str(rt_json),
                    '--runtime-root', str(new_runtime),
                ],
                capture_output=True,
                text=True,
                timeout=15,
            )
            self.assertEqual(dry_proc.returncode, 0, msg=dry_proc.stderr)
            dry_rep = json.loads(dry_proc.stdout)
            self.assertEqual(dry_rep['runtime_json']['action'], 'would_update')
            self.assertEqual(dry_rep['runtime_json']['runtime_root'], str(new_runtime.resolve()))
            self.assertEqual(dry_rep['runtime_json']['data_dir'], str(old_data.resolve()))
            self.assertEqual(dry_rep['runtime_json']['data_dir_reason'], 'auto_preserved_old_runtime_data')
            # Dry-run did not modify runtime.json
            self.assertEqual(json.loads(rt_json.read_text(encoding='utf-8')), {'runtime_root': str(old_runtime)})

            # 2. Apply with --update-runtime persists decoupled data_dir pointing to old live projects
            apply_proc = subprocess.run(
                [
                    sys.executable,
                    str(REPO_ROOT / 'sync_local_skills.py'),
                    '--apply',
                    '--update-runtime',
                    '--json',
                    '--source-dir', str(src_skills),
                    '--target-dir', str(target_dir),
                    '--runtime-json', str(rt_json),
                    '--runtime-root', str(new_runtime),
                ],
                capture_output=True,
                text=True,
                timeout=15,
            )
            self.assertEqual(apply_proc.returncode, 0, msg=apply_proc.stderr)
            apply_rep = json.loads(apply_proc.stdout)
            self.assertEqual(apply_rep['runtime_json']['action'], 'updated')
            saved_cfg = json.loads(rt_json.read_text(encoding='utf-8'))
            self.assertEqual(saved_cfg['runtime_root'], str(new_runtime.resolve()))
            self.assertEqual(saved_cfg['data_dir'], str(old_data.resolve()))

            # 3. Moving runtime_root again keeps previously preserved explicit data_dir intact
            third_runtime = root / 'third_runtime_checkout'
            third_runtime.mkdir()
            move_rep = sync_local_skills.sync_skills(
                source_dir=src_skills,
                target_dir=target_dir,
                apply=True,
                update_runtime=True,
                runtime_json_path=rt_json,
                runtime_root=third_runtime,
            )
            self.assertEqual(move_rep['runtime_json']['action'], 'updated')
            self.assertEqual(move_rep['runtime_json']['data_dir_reason'], 'preserved_existing_data_dir')
            saved_cfg2 = json.loads(rt_json.read_text(encoding='utf-8'))
            self.assertEqual(saved_cfg2['runtime_root'], str(third_runtime.resolve()))
            self.assertEqual(saved_cfg2['data_dir'], str(old_data.resolve()))

            # 4. Explicit --data-dir overrides preserved data_dir
            explicit_data = root / 'custom_ssd_data'
            override_proc = subprocess.run(
                [
                    sys.executable,
                    str(REPO_ROOT / 'sync_local_skills.py'),
                    '--apply',
                    '--update-runtime',
                    '--json',
                    '--source-dir', str(src_skills),
                    '--target-dir', str(target_dir),
                    '--runtime-json', str(rt_json),
                    '--runtime-root', str(third_runtime),
                    '--data-dir', str(explicit_data),
                ],
                capture_output=True,
                text=True,
                timeout=15,
            )
            self.assertEqual(override_proc.returncode, 0, msg=override_proc.stderr)
            override_rep = json.loads(override_proc.stdout)
            self.assertEqual(override_rep['runtime_json']['action'], 'updated')
            self.assertEqual(override_rep['runtime_json']['data_dir_reason'], 'explicit_override')
            saved_cfg3 = json.loads(rt_json.read_text(encoding='utf-8'))
            self.assertEqual(saved_cfg3['data_dir'], str(explicit_data.resolve()))

            # 5. If new_runtime/data already has its own projects and no explicit data_dir existed, do not force old data_dir
            populated_new = root / 'populated_new_runtime'
            (populated_new / 'data' / '999999999999').mkdir(parents=True)
            (populated_new / 'data' / '999999999999' / 'project.json').write_text('{"id":"999999999999"}', encoding='utf-8')
            rt_json_fresh = root / 'runtime_fresh.json'
            rt_json_fresh.write_text(json.dumps({'runtime_root': str(old_runtime)}) + '\n', encoding='utf-8')
            pop_rep = sync_local_skills.sync_skills(
                source_dir=src_skills,
                target_dir=target_dir,
                apply=True,
                update_runtime=True,
                runtime_json_path=rt_json_fresh,
                runtime_root=populated_new,
            )
            self.assertEqual(pop_rep['runtime_json']['action'], 'updated')
            saved_fresh = json.loads(rt_json_fresh.read_text(encoding='utf-8'))
            self.assertEqual(saved_fresh, {'runtime_root': str(populated_new.resolve())})


if __name__ == '__main__':
    unittest.main()
