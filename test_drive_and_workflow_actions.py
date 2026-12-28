#!/usr/bin/env python3
"""Unit & loopback HTTP integration tests for Google Drive Auto-Archiving,
Approve/Reject Decisions, Storage Summaries, and Fast Delete.

All tests execute strictly against isolated temporary `DATA` and `SADEQ_DRIVE_ROOT`
directories — NEVER touching Sadeq's real videos or real Google Drive!
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

import drive_archive as da
import review_notes as rn
import server
import video_hub as vh

ROOT = Path(__file__).resolve().parent


def _ffmpeg_bin() -> str:
    return shutil.which('ffmpeg') or '/opt/homebrew/bin/ffmpeg'


def _make_mp4(path: Path, dur: float = 2.0, color: str = '0x224466') -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        _ffmpeg_bin(), '-y', '-hide_banner', '-loglevel', 'error',
        '-f', 'lavfi', '-i', f'color=c={color}:s=270x480:r=24:d={dur:.2f}',
        '-f', 'lavfi', '-i', f'sine=frequency=440:duration={dur:.2f}',
        '-c:v', 'libx264', '-preset', 'ultrafast', '-pix_fmt', 'yuv420p',
        '-c:a', 'aac', '-b:a', '64k', '-movflags', '+faststart',
        str(path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    if res.returncode != 0:
        raise RuntimeError(res.stderr)
    return path


class DriveRoutingAndFolderSetupTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix='sadeq_drive_unit_')
        self.tmp = Path(self._tmp.name)
        self.data_dir = self.tmp / 'data'
        self.drive_root = self.tmp / 'My Drive 2'
        self.data_dir.mkdir(parents=True)
        self.drive_root.mkdir(parents=True)
        # Pre-seed existing dedicated hubs with sample user files that MUST remain untouched
        (self.drive_root / 'MS Group Hub' / '01-موسيقى-وصوت').mkdir(parents=True)
        (self.drive_root / 'MS Group Hub' / 'links-archive.json').write_text('{"keep":true}', encoding='utf-8')
        (self.drive_root / 'Ecom Creative Hub' / '07-مخرجات-جاهزة' / 'LETO-01').mkdir(parents=True)
        (self.drive_root / 'Ecom Creative Hub' / '07-مخرجات-جاهزة' / 'LETO-01' / 'existing.txt').write_text('keep', encoding='utf-8')

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_smart_project_routing_matches_all_existing_hubs_and_categories(self) -> None:
        cases = [
            ({'id': '68e35acbaab6', 'name': 'MS Group'}, 'MS Group Hub/07-مخرجات-جاهزة', True),
            ({'id': '4444f3916652', 'name': 'Leto Store — Ecom Creative Hub'}, 'Ecom Creative Hub/07-مخرجات-جاهزة', True),
            ({'id': '2d9c09ad26e8', 'name': 'ليتو — الفيديوهات الجديدة V5'}, 'Ecom Creative Hub/07-مخرجات-جاهزة', True),
            ({'id': 'cee8a2b74b11', 'name': 'ترندي '}, 'Sadeq Studio/تريندي', False),
            ({'id': '42f19a97cf19', 'name': 'تريندي | الباور بانك المغناطيسي | ٩ كانون الأول ٢٠٢٦'}, 'Sadeq Studio/تريندي/الباور بانك المغناطيسي', False),
            ({'id': 'ba4fbb466b13', 'name': 'تريندي • باقة السيارة • إعلانات ٩ كانون الأول ٢٠٢٦'}, 'Sadeq Studio/تريندي/باقة السيارة', False),
            ({'id': 'f4e0b292a6bb', 'name': 'تريندي — ستيكر المطلوبين Wanted'}, 'Sadeq Studio/تريندي/ستيكر المطلوبين Wanted', False),
            ({'id': 'f151edaa42b5', 'name': 'الأكاديمية'}, 'Sadeq Studio/الأكاديمية', False),
            ({'id': '76870d4639e6', 'name': 'مزرعتي'}, 'Sadeq Studio/مزرعتي', False),
            ({'id': '5426edf16814', 'name': '8Bit Science — علوم 8-بت'}, 'Sadeq Studio/8Bit Science', False),
            ({'id': 'bb6ac654d6e0', 'name': 'رواق دجلة — المعرض التفاعلي'}, 'Sadeq Studio/رواق دجلة', False),
            ({'id': '21899c1e4779', 'name': 'إحاطات المهام — Operation Beacon'}, 'Sadeq Studio/إحاطات المهام', False),
            ({'id': '416289882088', 'name': 'أخبار العراق — مسودات20ثانية'}, 'Sadeq Studio/أخبار العراق', False),
            ({'id': 'a0f0d897e573', 'name': 'الرتل — إحاطة الفلوجة 2016'}, 'Sadeq Studio/الرتل', False),
            ({'id': '001122334455', 'name': 'عميل جديد — حملة رمضان'}, 'Sadeq Studio/عميل جديد', False),
        ]
        for proj, expected_rel, expected_hub in cases:
            target = da.resolve_drive_target(proj, data_dir=self.data_dir, drive_root=self.drive_root)
            self.assertEqual(target['relative_path'], expected_rel, msg=f'Failed for {proj["name"]}')
            self.assertEqual(target['is_existing_hub'], expected_hub, msg=f'Hub flag failed for {proj["name"]}')

    def test_custom_project_override_and_traversal_guard(self) -> None:
        pid = 'f151edaa42b5'
        proj = {'id': pid, 'name': 'الأكاديمية'}
        # Path traversal MUST be rejected
        with self.assertRaises(ValueError):
            da.set_project_override(self.data_dir, pid, relative_path='../outside', drive_root=self.drive_root)
        with self.assertRaises(ValueError):
            da.set_project_override(self.data_dir, pid, relative_path='/etc/passwd', drive_root=self.drive_root)

        da.set_project_override(
            self.data_dir, pid,
            relative_path='Sadeq Studio/الأكاديمية/حملة خاصة',
            label='الأكاديمية — حملة خاصة',
            drive_root=self.drive_root,
        )
        t = da.resolve_drive_target(proj, data_dir=self.data_dir, drive_root=self.drive_root)
        self.assertEqual(t['relative_path'], 'Sadeq Studio/الأكاديمية/حملة خاصة')
        self.assertTrue(t['is_override'])

        da.set_project_override(self.data_dir, pid, clear=True, drive_root=self.drive_root)
        t2 = da.resolve_drive_target(proj, data_dir=self.data_dir, drive_root=self.drive_root)
        self.assertEqual(t2['relative_path'], 'Sadeq Studio/الأكاديمية')
        self.assertFalse(t2['is_override'])

    def test_ensure_drive_folders_creates_clean_tree_without_duplicating_ms_group(self) -> None:
        projects = [
            {'id': '68e35acbaab6', 'name': 'MS Group'},
            {'id': '2d9c09ad26e8', 'name': 'ليتو — الفيديوهات الجديدة V5'},
            {'id': 'f151edaa42b5', 'name': 'الأكاديمية'},
            {'id': '76870d4639e6', 'name': 'مزرعتي'},
            {'id': '42f19a97cf19', 'name': 'تريندي | الباور بانك المغناطيسي | ٩ كانون الأول ٢٠٢٦'},
        ]
        res = da.ensure_drive_folders(projects, data_dir=self.data_dir, drive_root=self.drive_root)
        self.assertTrue(res['ok'])
        self.assertTrue(res['drive_connected'])
        self.assertTrue((self.drive_root / 'Sadeq Studio').is_dir())
        self.assertTrue((self.drive_root / 'MS Group Hub' / '07-مخرجات-جاهزة').is_dir())
        self.assertTrue((self.drive_root / 'Ecom Creative Hub' / '07-مخرجات-جاهزة').is_dir())
        self.assertTrue((self.drive_root / 'Sadeq Studio' / 'الأكاديمية').is_dir())
        self.assertTrue((self.drive_root / 'Sadeq Studio' / 'مزرعتي').is_dir())
        self.assertTrue((self.drive_root / 'Sadeq Studio' / 'تريندي' / 'الباور بانك المغناطيسي').is_dir())
        # NEVER create duplicate Sadeq Studio/MS Group or Sadeq Studio/Leto!
        self.assertFalse((self.drive_root / 'Sadeq Studio' / 'MS Group').exists())
        self.assertFalse((self.drive_root / 'Sadeq Studio' / 'Leto').exists())
        # Existing user files untouched
        self.assertEqual((self.drive_root / 'MS Group Hub' / 'links-archive.json').read_text(encoding='utf-8'), '{"keep":true}')
        self.assertEqual((self.drive_root / 'Ecom Creative Hub' / '07-مخرجات-جاهزة' / 'LETO-01' / 'existing.txt').read_text(encoding='utf-8'), 'keep')

    def test_archive_verifies_sha256_and_protects_local_file_on_corruption(self) -> None:
        pid = '68e35acbaab6'
        wid = 'aabbccddeeff'
        exp_dir = self.data_dir / pid / 'exports' / 'v1'
        exp_dir.mkdir(parents=True)
        local_mp4 = exp_dir / 'final.mp4'
        payload = b'FAKE-MP4-BYTES-FOR-CHECKSUM-TEST-' * 4000
        local_mp4.write_bytes(payload)
        (exp_dir / 'edit.json').write_text('{"keep":"edit"}', encoding='utf-8')
        proj = {
            'id': pid,
            'name': 'MS Group',
            'source': str(self.tmp / 'source_readonly'),
            'assets': [],
            'video_works': [{'id': wid, 'title': 'إعلان الشركة الجديد'}],
            'exports': [{'work_id': wid, 'version': 'v1', 'path': str(local_mp4), 'duration': 2.0}],
        }

        # Simulate corrupt write on Drive -> MUST fail, delete bad Drive copy, and KEEP local final.mp4!
        def corrupt_copy(_src: Path, dest: Path) -> None:
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(b'CORRUPTED-SHORT-DATA')

        with mock.patch.object(da, '_stream_copy_atomic', side_effect=corrupt_copy):
            with self.assertRaises(RuntimeError):
                da.archive_work_export(
                    self.data_dir, proj, wid, clean_local=True, drive_root=self.drive_root
                )
        self.assertTrue(local_mp4.is_file(), 'Local final.mp4 MUST remain intact when Drive verification fails!')
        self.assertEqual(list((self.drive_root / 'MS Group Hub' / '07-مخرجات-جاهزة').glob('*.mp4')), [])

        # Real verified archive + clean_local=True -> exact SHA-256 on Drive, local final.mp4 removed, edit.json kept!
        expected_sha = hashlib.sha256(payload).hexdigest()
        res = da.archive_work_export(
            self.data_dir, proj, wid, clean_local=True, drive_root=self.drive_root
        )
        self.assertTrue(res['ok'])
        self.assertTrue(res['drive_archive']['verified'])
        self.assertEqual(res['drive_archive']['sha256'], expected_sha)
        self.assertEqual(res['drive_archive']['size_bytes'], len(payload))
        self.assertTrue(res['drive_archive']['is_existing_hub'])
        self.assertIn('MS Group Hub/07-مخرجات-جاهزة/', res['drive_archive']['relative_path'])
        self.assertTrue(Path(res['drive_archive']['path']).is_file())
        self.assertFalse(local_mp4.exists(), 'Local heavy final.mp4 should be removed after verified cleanup')
        self.assertTrue((exp_dir / 'edit.json').is_file(), 'Lightweight edit.json MUST be preserved!')
        self.assertEqual(res['freed_bytes'], len(payload))

        # Re-calling archive on already-cleaned work is cleanly idempotent
        res2 = da.archive_work_export(
            self.data_dir, proj, wid, clean_local=True, drive_root=self.drive_root
        )
        self.assertTrue(res2['ok'])
        self.assertTrue(res2['already_archived'])
        self.assertEqual(res2['freed_bytes'], 0)


class DriveWorkflowAndFastDeleteHttpTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix='sadeq_drive_http_')
        self.tmp_root = Path(self._tmp.name)
        self.orig_data = server.DATA
        self.orig_drive_env = os.environ.get('SADEQ_DRIVE_ROOT')

        server.DATA = (self.tmp_root / 'data').resolve()
        server.DATA.mkdir(parents=True, exist_ok=True)
        self.drive_root = (self.tmp_root / 'My Drive 2').resolve()
        self.drive_root.mkdir(parents=True, exist_ok=True)
        (self.drive_root / 'MS Group Hub' / '01-موسيقى-وصوت').mkdir(parents=True)
        (self.drive_root / 'Ecom Creative Hub' / '07-مخرجات-جاهزة').mkdir(parents=True)
        os.environ['SADEQ_DRIVE_ROOT'] = str(self.drive_root)

        self.media_ms = self.tmp_root / 'media_ms'
        self.media_leto = self.tmp_root / 'media_leto'
        self.media_acad = self.tmp_root / 'media_acad'
        self.src_ms = _make_mp4(self.media_ms / 'source_ms.mp4', dur=2.0, color='0x223355')
        self.src_leto = _make_mp4(self.media_leto / 'source_leto.mp4', dur=2.0, color='0x552233')
        self.src_acad = _make_mp4(self.media_acad / 'source_acad.mp4', dur=2.0, color='0x225533')

        self.httpd = ThreadingHTTPServer(('127.0.0.1', 0), server.H)
        self.port = self.httpd.server_address[1]
        self.base_url = f'http://127.0.0.1:{self.port}'
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=3)
        server.JOBS.clear()
        server.STATUS_CACHE.clear()
        server.DATA = self.orig_data
        if self.orig_drive_env is None:
            os.environ.pop('SADEQ_DRIVE_ROOT', None)
        else:
            os.environ['SADEQ_DRIVE_ROOT'] = self.orig_drive_env
        self._tmp.cleanup()

    def _http(self, method: str, path: str, body: dict | None = None, origin: str | None = None):
        url = self.base_url + path
        headers = {'Origin': origin if origin is not None else self.base_url}
        data = None
        if body is not None:
            data = json.dumps(body, ensure_ascii=False).encode('utf-8')
            headers['Content-Type'] = 'application/json'
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                raw = resp.read()
                ctype = resp.headers.get('Content-Type', '')
                return resp.status, (json.loads(raw.decode('utf-8')) if 'json' in ctype else raw)
        except urllib.error.HTTPError as err:
            raw = err.read()
            try:
                return err.code, json.loads(raw.decode('utf-8'))
            except Exception:
                return err.code, raw

    def _attach_export(self, pid: str, wid: str, version: str, src_mp4: Path) -> Path:
        exp_dir = server.DATA / pid / 'exports' / version
        exp_dir.mkdir(parents=True, exist_ok=True)
        out_mp4 = exp_dir / 'final.mp4'
        shutil.copy2(src_mp4, out_mp4)
        (exp_dir / 'edit.json').write_text(json.dumps({'id': pid, 'timeline': []}), encoding='utf-8')
        p = server.project(pid)
        p['exports'].append({
            'work_id': wid,
            'version': version,
            'duration': 2.0,
            'width': 270,
            'height': 480,
            'fps': 24.0,
            'path': str(out_mp4),
            'at': 1700000100.0,
        })
        server.save(p)
        rn.mark_export_ready_for_review(server.DATA, pid, wid, version)
        return out_mp4

    def test_end_to_end_drive_setup_decisions_archive_clean_and_fast_delete(self) -> None:
        # 1. Create MS Group, Leto, and Academy projects with works & exports
        _, p_ms = self._http('POST', '/api/create', {'name': 'MS Group', 'source': str(self.media_ms)})
        _, p_leto = self._http('POST', '/api/create', {'name': 'ليتو — الفيديوهات الجديدة V5', 'source': str(self.media_leto)})
        _, p_acad = self._http('POST', '/api/create', {'name': 'الأكاديمية', 'source': str(self.media_acad)})
        pid_ms, pid_leto, pid_acad = p_ms['id'], p_leto['id'], p_acad['id']

        self._http('POST', '/api/work-new', {'id': pid_ms, 'title': 'ريل MS الأول'})
        wid_ms_1 = server.project(pid_ms)['active_work_id']
        self._http('POST', '/api/work-new', {'id': pid_ms, 'title': 'ريل MS المرفوض'})
        wid_ms_2 = server.project(pid_ms)['active_work_id']

        self._http('POST', '/api/work-new', {'id': pid_leto, 'title': 'إعلان ليتو الذهبي'})
        wid_leto = server.project(pid_leto)['active_work_id']

        self._http('POST', '/api/work-new', {'id': pid_acad, 'title': 'درس الذكاء الاصطناعي'})
        wid_acad = server.project(pid_acad)['active_work_id']

        exp_ms_1 = self._attach_export(pid_ms, wid_ms_1, 'v1', self.src_ms)
        exp_ms_2 = self._attach_export(pid_ms, wid_ms_2, 'v2', self.src_ms)
        exp_leto = self._attach_export(pid_leto, wid_leto, 'v1', self.src_leto)
        exp_acad = self._attach_export(pid_acad, wid_acad, 'v1', self.src_acad)

        # 2. GET /api/drive/status & POST /api/drive/setup (with CSRF check)
        code, _ = self._http('POST', '/api/drive/setup', {}, origin='https://evil.example')
        self.assertEqual(code, 403)

        code, setup = self._http('POST', '/api/drive/setup', {})
        self.assertEqual(code, 200)
        self.assertTrue(setup['ok'])
        self.assertTrue(setup['drive_connected'])
        self.assertTrue((self.drive_root / 'MS Group Hub' / '07-مخرجات-جاهزة').is_dir())
        self.assertTrue((self.drive_root / 'Sadeq Studio' / 'الأكاديمية').is_dir())
        self.assertFalse((self.drive_root / 'Sadeq Studio' / 'MS Group').exists())

        code, dstat = self._http('GET', '/api/drive/status')
        self.assertEqual(code, 200)
        by_pid = {r['project_id']: r for r in dstat['projects']}
        self.assertEqual(by_pid[pid_ms]['drive_target']['relative_path'], 'MS Group Hub/07-مخرجات-جاهزة')
        self.assertTrue(by_pid[pid_ms]['drive_target']['is_existing_hub'])
        self.assertEqual(by_pid[pid_leto]['drive_target']['relative_path'], 'Ecom Creative Hub/07-مخرجات-جاهزة')
        self.assertTrue(by_pid[pid_leto]['drive_target']['is_existing_hub'])
        self.assertEqual(by_pid[pid_acad]['drive_target']['relative_path'], 'Sadeq Studio/الأكاديمية')
        self.assertFalse(by_pid[pid_acad]['drive_target']['is_existing_hub'])

        # 3. Decision: Reject wid_ms_2 with reason
        code, _ = self._http('POST', f'/api/review/{pid_ms}/{wid_ms_2}/decision', {'decision': 'reject'}, origin='https://evil.example')
        self.assertEqual(code, 403)

        code, rej = self._http('POST', f'/api/review/{pid_ms}/{wid_ms_2}/decision', {
            'decision': 'reject',
            'reason': 'الصوت يحتاج تعديل',
        })
        self.assertEqual(code, 200)
        self.assertEqual(rej['decision'], 'rejected')
        self.assertEqual(rej['workflow_status'], 'rejected')
        self.assertEqual(rej['decision_reason'], 'الصوت يحتاج تعديل')

        # 4. Decision: Approve wid_ms_1 + archive_to_drive=True + clean_local=True
        ms1_size = exp_ms_1.stat().st_size
        ms1_sha = hashlib.sha256(exp_ms_1.read_bytes()).hexdigest()
        code, appr = self._http('POST', f'/api/review/{pid_ms}/{wid_ms_1}/decision', {
            'decision': 'approve',
            'reason': 'ممتاز للنشر',
            'archive_to_drive': True,
            'clean_local': True,
        })
        self.assertEqual(code, 200, msg=appr)
        self.assertEqual(appr['decision'], 'approved')
        self.assertEqual(appr['workflow_status'], 'approved')
        self.assertEqual(appr['freed_bytes'], ms1_size)
        self.assertTrue(appr['drive_archive']['verified'])
        self.assertTrue(appr['drive_archive']['local_cleaned'])
        self.assertEqual(appr['drive_archive']['sha256'], ms1_sha)
        self.assertIn('MS Group Hub/07-مخرجات-جاهزة/', appr['drive_archive']['relative_path'])
        self.assertFalse(exp_ms_1.exists(), 'Local final.mp4 must be cleaned after verified Drive copy')
        self.assertTrue((exp_ms_1.parent / 'edit.json').is_file(), 'edit.json must stay preserved')
        self.assertTrue(self.src_ms.is_file(), 'Original source media MUST remain untouched!')

        # Cached poster thumbnail AND playback fallback STILL return 200 after local MP4 cleanup!
        code, jpg = self._http('GET', f'/hub-thumb/{pid_ms}/{wid_ms_1}/v1.jpg')
        self.assertEqual(code, 200)
        self.assertTrue(jpg.startswith(b'\xff\xd8'))
        code, mp4_stream = self._http('GET', f'/export/{pid_ms}/v1/final.mp4')
        self.assertEqual(code, 200)
        self.assertEqual(len(mp4_stream), ms1_size)

        # 5. Review GET exposes enriched storage, decision, drive_target, and drive_archive
        code, rev_get = self._http('GET', f'/api/review/{pid_ms}/{wid_ms_1}')
        self.assertEqual(code, 200)
        self.assertEqual(rev_get['decision'], 'approved')
        self.assertEqual(rev_get['workflow_status'], 'approved')
        self.assertEqual(rev_get['drive_target']['relative_path'], 'MS Group Hub/07-مخرجات-جاهزة')
        self.assertTrue(rev_get['drive_archive']['local_cleaned'])
        self.assertIn('local_size_bytes', rev_get)
        self.assertIn('exports_size_bytes', rev_get)

        # 6. Approve wid_leto & wid_acad without archiving yet, then test bulk archive mode="approved"
        self._http('POST', f'/api/review/{pid_leto}/{wid_leto}/decision', {'decision': 'approve'})
        self._http('POST', f'/api/review/{pid_acad}/{wid_acad}/decision', {'decision': 'approve'})

        # Simulate active job on pid_acad -> single archive with clean_local=True MUST return 409!
        server.JOBS[pid_acad] = {'running': True, 'kind': 'export', 'message': 'busy'}
        code, busy_err = self._http('POST', '/api/drive/archive', {
            'project_id': pid_acad,
            'work_id': wid_acad,
            'clean_local': True,
        })
        self.assertEqual(code, 409)
        # Bulk archive mode="approved" with clean_local=True archives Leto and skips busy Academy!
        leto_size = exp_leto.stat().st_size
        code, bulk = self._http('POST', '/api/drive/archive', {'mode': 'approved', 'clean_local': True})
        self.assertEqual(code, 200)
        self.assertEqual(bulk['mode'], 'approved')
        self.assertEqual(bulk['archived_count'], 1)
        self.assertEqual(bulk['items'][0]['project_id'], pid_leto)
        self.assertEqual(bulk['freed_bytes'], leto_size)
        self.assertFalse(exp_leto.exists())
        self.assertTrue(exp_acad.is_file(), 'Busy project export must NOT be cleaned while job is running')
        server.JOBS.pop(pid_acad, None)

        # 7. GET /api/hub verifies storage_summary, counts, and status filters (approved/rejected/archived)
        code, hub = self._http('GET', '/api/hub')
        self.assertEqual(code, 200)
        self.assertIn('storage_summary', hub)
        self.assertTrue(hub['storage_summary']['drive_connected'])
        self.assertEqual(hub['counts']['approved'], 3)
        self.assertEqual(hub['counts']['rejected'], 1)
        self.assertEqual(hub['counts']['archived'], 2)

        code, hub_rej = self._http('GET', '/api/hub?status=rejected')
        self.assertEqual(code, 200)
        self.assertEqual(hub_rej['total_videos'], 1)
        self.assertEqual(hub_rej['videos'][0]['work_id'], wid_ms_2)

        code, hub_arch = self._http('GET', '/api/hub?status=archived')
        self.assertEqual(code, 200)
        self.assertEqual(hub_arch['total_videos'], 2)

        # 8. Fast Delete (`POST /api/work/delete`) safety guards & cleanup
        # 8a. CSRF rejected
        code, _ = self._http('POST', '/api/work/delete', {'project_id': pid_ms, 'work_id': wid_ms_2, 'confirm': True}, origin='https://evil.example')
        self.assertEqual(code, 403)
        # 8b. Missing confirm rejected
        code, _ = self._http('POST', '/api/work/delete', {'project_id': pid_ms, 'work_id': wid_ms_2, 'confirm': False})
        self.assertEqual(code, 400)
        # 8c. Active job running guard -> 409
        server.JOBS[pid_ms] = {'running': True, 'kind': 'export', 'message': 'exporting'}
        code, _ = self._http('POST', '/api/work/delete', {'project_id': pid_ms, 'work_id': wid_ms_2, 'confirm': True})
        self.assertEqual(code, 409)
        server.JOBS.pop(pid_ms, None)

        # Pre-generate thumbnail for wid_ms_2 to verify Fast Delete also removes its hub thumb!
        tc, _ = self._http('GET', f'/hub-thumb/{pid_ms}/{wid_ms_2}/v2.jpg')
        self.assertEqual(tc, 200)
        thumb_ms_2 = vh.cached_hub_thumbnail_path(server.DATA, pid_ms, wid_ms_2, 'v2')
        self.assertTrue(thumb_ms_2.is_file())

        # 8d. Execute Fast Delete on rejected wid_ms_2 (which is currently active_work_id!)
        exp_ms_2_size = exp_ms_2.stat().st_size
        code, deleted = self._http('POST', '/api/work/delete', {
            'project_id': pid_ms,
            'work_id': wid_ms_2,
            'confirm': True,
        })
        self.assertEqual(code, 200, msg=deleted)
        self.assertTrue(deleted['ok'])
        self.assertEqual(deleted['deleted_work_id'], wid_ms_2)
        self.assertGreaterEqual(deleted['freed_bytes'], exp_ms_2_size)
        self.assertEqual(deleted['remaining_works'], 1)
        self.assertEqual(deleted['active_work_id'], wid_ms_1)

        # Verify target artifacts are GONE while sibling work, Drive archive, and source media stay 100% intact!
        self.assertFalse((server.DATA / pid_ms / 'works' / wid_ms_2).exists())
        self.assertFalse((server.DATA / pid_ms / 'exports' / 'v2').exists())
        self.assertFalse(thumb_ms_2.exists())
        self.assertTrue((server.DATA / pid_ms / 'works' / wid_ms_1 / 'edit.json').is_file())
        self.assertTrue(Path(appr['drive_archive']['path']).is_file(), 'Drive archive must stay untouched')
        self.assertTrue(self.src_ms.is_file(), 'Source media MUST stay strictly read-only and intact!')

        # 8e. Delete the last remaining work of Academy -> active_work_id becomes None cleanly
        code, del_last = self._http('POST', '/api/work/delete', {
            'project_id': pid_acad,
            'work_id': wid_acad,
            'confirm': True,
        })
        self.assertEqual(code, 200)
        self.assertEqual(del_last['remaining_works'], 0)
        self.assertIsNone(del_last['active_work_id'])
        self.assertTrue(self.src_acad.is_file(), 'Source media MUST remain untouched after deleting last work!')

        # 9. Verify workflow.py CLI commands against our isolated loopback test server
        wf_proc = subprocess.run(
            [sys.executable, str(ROOT / 'workflow.py'), '--url', self.base_url, 'drive-status'],
            capture_output=True, text=True, timeout=20,
        )
        self.assertEqual(wf_proc.returncode, 0, msg=wf_proc.stderr)
        wf_data = json.loads(wf_proc.stdout)
        self.assertTrue(wf_data['drive_connected'])


if __name__ == '__main__':
    unittest.main()
