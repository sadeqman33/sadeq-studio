"""Offline/mocked unit tests for ElevenLabs integration in Sadeq Studio.

Covers:
1. env_loader.py (.env parsing, non-overwrite semantics, zero secret returns)
2. elevenlabs_client.mjs (Node syntax check + offline status probe with dummy key)
3. elevenlabs_bridge.py (status, list_voices, generate_voiceover, generate_sfx,
   path containment, v4 voiceSettings rules, key redaction on errors)
4. server.py loopback HTTP routes (/api/elevenlabs/status, /api/elevenlabs/voices,
   POST /api/elevenlabs/tts, POST /api/elevenlabs/sfx, GET /sfx/<pid>/<id>,
   CSRF origin enforcement, conflict guards, Timeline v2 audio_tracks.sfx validation)
5. mcp_server.py JSON-RPC 2.0 integration for all 4 ElevenLabs MCP tools (23 total)
6. Zero live network calls & zero API key leakage anywhere in responses or logs.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

import elevenlabs_bridge as el
import env_loader
import mcp_server
import server
import timeline_v2 as tv2
import voiceover as vo

REPO_ROOT = Path(__file__).resolve().parent
DUMMY_KEY = 'sk_test_dummy_never_leak_99887766'


def _make_sample_wav(dest: Path, duration: float = 0.6, freq: int = 520) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    server.command([
        server.FFMPEG, '-v', 'error', '-f', 'lavfi',
        '-i', f'sine=frequency={freq}:duration={duration}',
        '-ar', '48000', '-ac', '2', '-y', str(dest),
    ])
    return dest


def _make_sample_mp3(dest: Path, duration: float = 0.6, freq: int = 660) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    server.command([
        server.FFMPEG, '-v', 'error', '-f', 'lavfi',
        '-i', f'sine=frequency={freq}:duration={duration}',
        '-ar', '44100', '-ac', '2', '-c:a', 'libmp3lame', '-b:a', '128k',
        '-y', str(dest),
    ])
    return dest


class EnvLoaderTests(unittest.TestCase):
    def test_load_dotenv_parsing_and_precedence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env_file = Path(tmp) / '.env'
            env_file.write_text(
                '# comment line\n'
                f'ELEVENLABS_API_KEY="{DUMMY_KEY}"\n'
                "export FOO_QUOTED='hello # kept'\n"
                'BAR_PLAIN=plain_val # trailing comment\n'
                'INVALID-KEY=ignored\n',
                encoding='utf-8',
            )
            fake_env: dict[str, str] = {'BAR_PLAIN': 'already_set'}
            loaded = env_loader.load_dotenv(env_file, environ=fake_env)
            # Returns key names only, never secret values
            self.assertEqual(loaded, ['ELEVENLABS_API_KEY', 'FOO_QUOTED'])
            self.assertNotIn(DUMMY_KEY, json.dumps(loaded))
            self.assertEqual(fake_env['ELEVENLABS_API_KEY'], DUMMY_KEY)
            self.assertEqual(fake_env['FOO_QUOTED'], 'hello # kept')
            self.assertEqual(fake_env['BAR_PLAIN'], 'already_set')
            self.assertNotIn('INVALID-KEY', fake_env)

            # override=True replaces existing values
            loaded_ov = env_loader.load_dotenv(env_file, override=True, environ=fake_env)
            self.assertIn('BAR_PLAIN', loaded_ov)
            self.assertEqual(fake_env['BAR_PLAIN'], 'plain_val')

    def test_missing_env_file_is_safe_noop(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake_env: dict[str, str] = {}
            self.assertEqual(env_loader.load_dotenv(Path(tmp) / 'missing.env', environ=fake_env), [])
            self.assertEqual(fake_env, {})


class NodeClientOfflineTests(unittest.TestCase):
    def test_node_syntax_check(self) -> None:
        node = el._find_node()
        self.assertTrue(node, 'Node.js must be installed')
        proc = subprocess.run(
            [node, '--check', str(REPO_ROOT / 'elevenlabs_client.mjs')],
            capture_output=True,
            text=True,
            cwd=str(REPO_ROOT),
            timeout=15,
        )
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)

    def test_node_status_loads_env_file_without_leaking_key(self) -> None:
        node = el._find_node()
        self.assertTrue(node)
        with tempfile.TemporaryDirectory() as tmp:
            tmp_env = Path(tmp) / '.env'
            tmp_env.write_text(f'ELEVENLABS_API_KEY={DUMMY_KEY}\n', encoding='utf-8')
            clean_env = {k: v for k, v in os.environ.items() if k != 'ELEVENLABS_API_KEY'}
            clean_env['SADEQ_ENV_FILE'] = str(tmp_env)

            proc = subprocess.run(
                [node, str(REPO_ROOT / 'elevenlabs_client.mjs'), 'status'],
                input='{}',
                capture_output=True,
                text=True,
                cwd=str(REPO_ROOT),
                env=clean_env,
                timeout=15,
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr)
            self.assertNotIn(DUMMY_KEY, proc.stdout)
            self.assertNotIn(DUMMY_KEY, proc.stderr)
            data = json.loads(proc.stdout.strip())
            self.assertTrue(data['ok'])
            self.assertTrue(data['configured'])
            self.assertTrue(data['sdk_available'])
            self.assertEqual(data['sdk_package'], '@elevenlabs/elevenlabs-js')
            self.assertEqual(data['default_tts_model'], 'eleven_v4')
            self.assertEqual(data['default_sfx_model'], 'eleven_text_to_sound_v3')
            self.assertEqual(data['default_voice_id'], 'JBFqnCBsd6RMkjVDRZzb')

    def test_node_status_unconfigured_when_env_missing(self) -> None:
        node = el._find_node()
        self.assertTrue(node)
        with tempfile.TemporaryDirectory() as tmp:
            clean_env = {k: v for k, v in os.environ.items() if k != 'ELEVENLABS_API_KEY'}
            clean_env['SADEQ_ENV_FILE'] = str(Path(tmp) / 'does-not-exist.env')
            proc = subprocess.run(
                [node, str(REPO_ROOT / 'elevenlabs_client.mjs'), 'status'],
                input='{}',
                capture_output=True,
                text=True,
                cwd=str(REPO_ROOT),
                env=clean_env,
                timeout=15,
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr)
            data = json.loads(proc.stdout.strip())
            self.assertFalse(data['configured'])
            self.assertTrue(data['sdk_available'])


class BridgeUnitTests(unittest.TestCase):
    def test_status_never_leaks_key_and_reports_flags(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            missing_env = str(Path(tmp) / 'none.env')
            with patch.dict(os.environ, {'ELEVENLABS_API_KEY': DUMMY_KEY, 'SADEQ_ENV_FILE': missing_env}):
                with patch.object(el, '_run_client', return_value={'ok': True, 'configured': True, 'sdk_available': True, 'sdk_version': '2.81.0'}):
                    st = el.status()
            serialized = json.dumps(st, ensure_ascii=False)
            self.assertNotIn(DUMMY_KEY, serialized)
            self.assertTrue(st['configured'])
            self.assertTrue(st['sdk_available'])
            self.assertEqual(st['default_tts_model'], 'eleven_v4')
            self.assertEqual(st['default_sfx_model'], 'eleven_text_to_sound_v3')

    def test_list_voices_requires_key_and_filters(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            missing_env = str(Path(tmp) / 'none.env')
            with patch.dict(os.environ, {'ELEVENLABS_API_KEY': '', 'SADEQ_ENV_FILE': missing_env}):
                with self.assertRaisesRegex(ValueError, 'ELEVENLABS_API_KEY'):
                    el.list_voices()

            sample_voices = [
                {'voice_id': 'JBFqnCBsd6RMkjVDRZzb', 'name': 'George', 'category': 'premade', 'description': 'Warm narrative', 'labels': {'accent': 'british'}},
                {'voice_id': 'custom_01', 'name': 'Sadeq Clone', 'category': 'cloned', 'description': 'Iraqi Arabic', 'labels': {'language': 'ar'}},
            ]
            with patch.dict(os.environ, {'ELEVENLABS_API_KEY': DUMMY_KEY, 'SADEQ_ENV_FILE': missing_env}):
                with patch.object(el, '_run_client', return_value={'ok': True, 'voices': sample_voices}):
                    premade = el.list_voices(category='premade')
                    self.assertEqual(premade['count'], 1)
                    self.assertEqual(premade['voices'][0]['voice_id'], 'JBFqnCBsd6RMkjVDRZzb')

                    iraqi = el.list_voices(search='iraqi')
                    self.assertEqual(iraqi['count'], 1)
                    self.assertEqual(iraqi['voices'][0]['voice_id'], 'custom_01')

    def test_generate_voiceover_validation_v4_rules_and_containment(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'voiceovers'
            root.mkdir()
            outside = Path(tmp) / 'escape.mp3'
            inside = root / 'ok.mp3'
            missing_env = str(Path(tmp) / 'none.env')

            with patch.dict(os.environ, {'ELEVENLABS_API_KEY': DUMMY_KEY, 'SADEQ_ENV_FILE': missing_env}):
                # Reject path escape outside allowed_root
                with self.assertRaisesRegex(ValueError, 'data directory'):
                    el.generate_voiceover('مرحبا', out_path=outside, allowed_root=root)

                # Reject empty text & bad ranges
                with self.assertRaises(ValueError):
                    el.generate_voiceover('   ', out_path=inside, allowed_root=root)
                with self.assertRaises(ValueError):
                    el.generate_voiceover('مرحبا', out_path=inside, stability=1.5, allowed_root=root)

                captured: dict = {}

                def fake_run(cmd, payload, timeout=180.0):
                    captured['cmd'] = cmd
                    captured['payload'] = payload
                    Path(payload['out_path']).write_bytes(b'ID3fake-mp3-bytes')
                    return {'ok': True, 'bytes': 17}

                with patch.object(el, '_run_client', side_effect=fake_run):
                    res = el.generate_voiceover(
                        'أهلاً بيك بسادق استوديو',
                        voice_id='JBFqnCBsd6RMkjVDRZzb',
                        out_path=inside,
                        model_id='eleven_v4',
                        language_code='ar',
                        stability=0.6,
                        similarity_boost=0.75,
                        style=0.4,  # MUST be omitted on eleven_v4
                        speed=1.1,  # MUST be omitted on eleven_v4
                        allowed_root=root,
                    )
                self.assertTrue(res['ok'])
                self.assertEqual(captured['cmd'], 'tts')
                self.assertEqual(captured['payload']['model_id'], 'eleven_v4')
                self.assertEqual(captured['payload']['language_code'], 'ar')
                self.assertEqual(captured['payload']['stability'], 0.6)
                self.assertEqual(captured['payload']['similarity_boost'], 0.75)
                self.assertNotIn('style', captured['payload'])
                self.assertNotIn('speed', captured['payload'])

    def test_generate_sfx_validation_and_defaults(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'sfx'
            root.mkdir()
            inside = root / 'whoosh.mp3'
            missing_env = str(Path(tmp) / 'none.env')

            with patch.dict(os.environ, {'ELEVENLABS_API_KEY': DUMMY_KEY, 'SADEQ_ENV_FILE': missing_env}):
                with self.assertRaises(ValueError):
                    el.generate_sfx('whoosh', out_path=inside, duration_seconds=0.1, allowed_root=root)
                with self.assertRaises(ValueError):
                    el.generate_sfx('whoosh', out_path=inside, duration_seconds=45.0, allowed_root=root)
                with self.assertRaises(ValueError):
                    el.generate_sfx('whoosh', out_path=inside, prompt_influence=1.5, allowed_root=root)

                captured: dict = {}

                def fake_run(cmd, payload, timeout=180.0):
                    captured['cmd'] = cmd
                    captured['payload'] = payload
                    Path(payload['out_path']).write_bytes(b'ID3sfx-bytes')
                    return {'ok': True, 'bytes': 12}

                with patch.object(el, '_run_client', side_effect=fake_run):
                    res = el.generate_sfx(
                        'Subtle cinematic transition whoosh',
                        out_path=inside,
                        duration_seconds=1.2,
                        prompt_influence=0.6,
                        loop=False,
                        allowed_root=root,
                    )
                self.assertTrue(res['ok'])
                self.assertEqual(captured['cmd'], 'sfx')
                self.assertEqual(captured['payload']['model_id'], 'eleven_text_to_sound_v3')
                self.assertEqual(captured['payload']['duration_seconds'], 1.2)
                self.assertEqual(captured['payload']['prompt_influence'], 0.6)

    def test_error_redacts_api_key(self) -> None:
        with patch.dict(os.environ, {'ELEVENLABS_API_KEY': DUMMY_KEY}):
            redacted = el._sanitize(f'HTTP 401 failed with xi-api-key={DUMMY_KEY}')
            self.assertNotIn(DUMMY_KEY, redacted)
            self.assertIn('[REDACTED]', redacted)


class ServerAndMCPElevenLabsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.old_data = server.DATA
        server.DATA = self.root / 'data'
        server.DATA.mkdir(parents=True, exist_ok=True)
        self.source = self.root / 'source'
        self.source.mkdir()
        self.sample_src = self.source / 'clip.txt'
        self.sample_src.write_text('read-only source', encoding='utf-8')
        self.sample_src_sha = hashlib.sha256(self.sample_src.read_bytes()).hexdigest()

        self.p = server.create('مشروع ElevenLabs', str(self.source))
        self.pid = self.p['id']
        self.p = server.project(self.pid)
        self.wid = self.p.get('active_work_id')

        # Pre-generate tiny valid local audio fixtures via FFmpeg (zero network!)
        self.fixture_tts = _make_sample_mp3(self.root / 'fixtures' / 'tts.mp3', duration=0.8, freq=520)
        self.fixture_sfx = _make_sample_wav(self.root / 'fixtures' / 'sfx.wav', duration=0.5, freq=880)

        self.httpd = ThreadingHTTPServer(('127.0.0.1', 0), server.H)
        self.base_url = f'http://127.0.0.1:{self.httpd.server_port}'
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=5)
        server.DATA = self.old_data
        self.tmp.cleanup()

    def _http(self, method: str, path: str, body: dict | None = None, *, origin: str | None = None) -> tuple[int, bytes]:
        headers: dict[str, str] = {}
        raw = None
        if body is not None:
            raw = json.dumps(body, ensure_ascii=False).encode('utf-8')
            headers['Content-Type'] = 'application/json'
            headers['Origin'] = origin if origin is not None else self.base_url
        req = urllib.request.Request(self.base_url + path, data=raw, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                return resp.status, resp.read()
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read()

    def _mock_tts(self, text, voice_id=None, out_path=None, **kwargs):
        dest = Path(out_path)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(self.fixture_tts, dest)
        return {
            'ok': True,
            'provider': 'ElevenLabs',
            'path': str(dest),
            'bytes': dest.stat().st_size,
            'voice_id': voice_id or el.DEFAULT_VOICE_ID,
            'model_id': kwargs.get('model_id') or el.DEFAULT_TTS_MODEL,
            'output_format': kwargs.get('output_format') or el.DEFAULT_OUTPUT_FORMAT,
            'language_code': kwargs.get('language_code'),
            'text_chars': len(text),
        }

    def _mock_sfx(self, prompt, out_path=None, **kwargs):
        dest = Path(out_path)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(self.fixture_sfx, dest)
        return {
            'ok': True,
            'provider': 'ElevenLabs',
            'path': str(dest),
            'bytes': dest.stat().st_size,
            'prompt': prompt,
            'model_id': kwargs.get('model_id') or el.DEFAULT_SFX_MODEL,
            'output_format': kwargs.get('output_format') or el.DEFAULT_OUTPUT_FORMAT,
            'duration_seconds': kwargs.get('duration_seconds'),
            'prompt_influence': kwargs.get('prompt_influence'),
            'loop': bool(kwargs.get('loop', False)),
        }

    def test_server_elevenlabs_routes_csrf_storage_and_mcp_tools(self) -> None:
        mock_status = {
            'ok': True,
            'provider': 'ElevenLabs',
            'configured': True,
            'sdk_available': True,
            'sdk_package': '@elevenlabs/elevenlabs-js',
            'sdk_version': '2.81.0',
            'default_voice_id': el.DEFAULT_VOICE_ID,
            'default_tts_model': el.DEFAULT_TTS_MODEL,
            'default_sfx_model': el.DEFAULT_SFX_MODEL,
            'mcp_url': el.HOSTED_MCP_URL,
            'message': 'جاهز',
        }
        mock_voices = {
            'ok': True,
            'provider': 'ElevenLabs',
            'count': 2,
            'voices': [
                {'voice_id': 'JBFqnCBsd6RMkjVDRZzb', 'name': 'George', 'category': 'premade', 'description': 'Narrative', 'labels': {}},
                {'voice_id': 'EXAVITQu4vr4xnSDxMaL', 'name': 'Sarah', 'category': 'premade', 'description': 'Soft', 'labels': {}},
            ],
        }

        missing_env = str(self.root / 'none.env')
        with (
            patch.dict(os.environ, {'ELEVENLABS_API_KEY': DUMMY_KEY, 'SADEQ_ENV_FILE': missing_env}),
            patch.object(el, 'status', return_value=mock_status),
            patch.object(el, 'list_voices', return_value=mock_voices),
            patch.object(el, 'generate_voiceover', side_effect=self._mock_tts),
            patch.object(el, 'generate_sfx', side_effect=self._mock_sfx),
        ):
            # 1. GET /api/elevenlabs/status & /api/elevenlabs/voices
            code, raw = self._http('GET', '/api/elevenlabs/status')
            self.assertEqual(code, 200)
            self.assertNotIn(DUMMY_KEY.encode(), raw)
            st = json.loads(raw)
            self.assertTrue(st['configured'])
            self.assertTrue(st['sdk_available'])

            code, raw = self._http('GET', '/api/elevenlabs/voices?category=premade')
            self.assertEqual(code, 200)
            self.assertEqual(json.loads(raw)['count'], 2)

            # 2. CSRF protection on POST /api/elevenlabs/tts and /api/elevenlabs/sfx
            code, _ = self._http('POST', '/api/elevenlabs/tts', {'project_id': self.pid, 'text': 'مرحبا'}, origin='http://evil.example')
            self.assertEqual(code, 403)
            code, _ = self._http('POST', '/api/elevenlabs/sfx', {'project_id': self.pid, 'prompt': 'whoosh'}, origin='http://evil.example')
            self.assertEqual(code, 403)

            # 3. Conflict guard rejects stale base_fingerprint with 409
            code, _ = self._http('POST', '/api/elevenlabs/tts', {
                'project_id': self.pid,
                'text': 'مرحبا',
                'work_id': self.wid,
                'base_fingerprint': 'stale_fp',
            })
            self.assertEqual(code, 409)

            # 4. End-to-end MCP JSON-RPC 2.0 server against loopback Studio server
            mcp = mcp_server.SadeqStudioMCPServer(base_url=self.base_url, data_dir=server.DATA)

            # tools/list exposes all 24 tools including 4 ElevenLabs tools
            list_resp = mcp.handle_message({'jsonrpc': '2.0', 'id': 1, 'method': 'tools/list'})
            tools = list_resp['result']['tools']
            tool_names = [t['name'] for t in tools]
            self.assertEqual(len(tool_names), 24)
            for name in ('elevenlabs_status', 'elevenlabs_list_voices', 'elevenlabs_generate_voiceover', 'elevenlabs_generate_sfx'):
                self.assertIn(name, tool_names)

            # MCP call: elevenlabs_status
            r_st = mcp.handle_message({'jsonrpc': '2.0', 'id': 2, 'method': 'tools/call', 'params': {'name': 'elevenlabs_status', 'arguments': {}}})
            self.assertFalse(r_st['result']['isError'])
            st_txt = r_st['result']['content'][0]['text']
            self.assertNotIn(DUMMY_KEY, st_txt)
            self.assertTrue(json.loads(st_txt)['configured'])

            # MCP call: elevenlabs_list_voices
            r_v = mcp.handle_message({'jsonrpc': '2.0', 'id': 3, 'method': 'tools/call', 'params': {'name': 'elevenlabs_list_voices', 'arguments': {'category': 'premade'}}})
            self.assertFalse(r_v['result']['isError'])
            self.assertEqual(json.loads(r_v['result']['content'][0]['text'])['count'], 2)

            # MCP call: elevenlabs_generate_voiceover
            fresh_fp = server.edit_fingerprint(server.project(self.pid))
            r_tts = mcp.handle_message({
                'jsonrpc': '2.0', 'id': 4, 'method': 'tools/call',
                'params': {
                    'name': 'elevenlabs_generate_voiceover',
                    'arguments': {
                        'project_id': self.pid,
                        'text': 'أهلاً بيكم بعرض سادق استوديو الجديد',
                        'voice_id': 'JBFqnCBsd6RMkjVDRZzb',
                        'model_id': 'eleven_v4',
                        'language_code': 'ar',
                        'attach': True,
                        'offset': 0.25,
                        'gain': 0.85,
                        'original_gain': 0.35,
                        'work_id': self.wid,
                        'base_fingerprint': fresh_fp,
                    },
                },
            })
            self.assertFalse(r_tts['result']['isError'], msg=r_tts)
            tts_txt = r_tts['result']['content'][0]['text']
            self.assertNotIn(DUMMY_KEY, tts_txt)
            tts_data = json.loads(tts_txt)
            self.assertTrue(tts_data['ok'])
            self.assertTrue(tts_data['attached'])
            self.assertEqual(tts_data['asset']['provider_hint'], 'elevenlabs')
            self.assertTrue(Path(tts_data['asset']['path']).resolve().is_relative_to((server.DATA / self.pid / 'voiceovers').resolve()))
            self.assertTrue(Path(tts_data['asset']['path']).is_file())
            self.assertIn(f'project={self.pid}', tts_data['editor_url'])

            # Voiceover integrates cleanly with voiceover.py active() and GET /voiceover/<pid>/<id>
            saved_p = server.project(self.pid)
            active_vo = vo.active(saved_p)
            self.assertIsNotNone(active_vo)
            self.assertEqual(active_vo[1]['id'], tts_data['asset']['id'])
            self.assertEqual(saved_p['voiceover']['offset'], 0.25)
            code, audio_bytes = self._http('GET', tts_data['audio_url'])
            self.assertEqual(code, 200)
            self.assertTrue(audio_bytes.startswith(b'RIFF'))

            # MCP call: elevenlabs_generate_sfx
            fresh_fp2 = server.edit_fingerprint(server.project(self.pid))
            r_sfx = mcp.handle_message({
                'jsonrpc': '2.0', 'id': 5, 'method': 'tools/call',
                'params': {
                    'name': 'elevenlabs_generate_sfx',
                    'arguments': {
                        'project_id': self.pid,
                        'prompt': 'Soft cinematic glass whoosh transition',
                        'duration_seconds': 0.5,
                        'prompt_influence': 0.5,
                        'output_format': 'wav_44100',
                        'attach': True,
                        'at': 1.25,
                        'volume_db': -20.0,
                        'pitch_jitter': 0.02,
                        'sfx_id': 'el_whoosh_01',
                        'work_id': self.wid,
                        'base_fingerprint': fresh_fp2,
                    },
                },
            })
            self.assertFalse(r_sfx['result']['isError'], msg=r_sfx)
            sfx_txt = r_sfx['result']['content'][0]['text']
            self.assertNotIn(DUMMY_KEY, sfx_txt)
            sfx_data = json.loads(sfx_txt)
            self.assertTrue(sfx_data['ok'])
            self.assertTrue(sfx_data['attached'])
            self.assertEqual(sfx_data['sfx']['id'], 'el_whoosh_01')
            self.assertTrue(Path(sfx_data['sfx']['path']).resolve().is_relative_to((server.DATA / self.pid / 'sfx').resolve()))
            self.assertTrue(Path(sfx_data['sfx']['path']).is_file())

            # Validate attached audio_tracks.sfx against Timeline v2 validator!
            saved_p2 = server.project(self.pid)
            col = tv2._Collector()
            validated_at = tv2._validate_audio_tracks(col, saved_p2['audio_tracks'])
            self.assertEqual(col.errors, [], msg=col.errors)
            self.assertEqual(len(validated_at['sfx']), 1)
            self.assertEqual(validated_at['sfx'][0]['id'], 'el_whoosh_01')
            self.assertEqual(validated_at['sfx'][0]['at'], 1.25)

            # GET /sfx/<pid>/<sfx_id> serves generated SFX audio
            code, sfx_bytes = self._http('GET', sfx_data['audio_url'])
            self.assertEqual(code, 200)
            self.assertGreater(len(sfx_bytes), 44)

            # Source folder remained strictly read-only
            self.assertEqual(hashlib.sha256(self.sample_src.read_bytes()).hexdigest(), self.sample_src_sha)
            self.assertEqual([p.name for p in self.source.iterdir()], ['clip.txt'])

    def test_mcp_config_example_has_zero_secrets_and_both_servers(self) -> None:
        cfg_path = REPO_ROOT / 'elevenlabs_mcp_config.example.json'
        self.assertTrue(cfg_path.is_file())
        raw = cfg_path.read_text(encoding='utf-8')
        self.assertNotIn('sk_', raw)
        self.assertNotIn('ELEVENLABS_API_KEY', raw)
        doc = json.loads(raw)
        servers = doc['mcpServers']
        self.assertIn('sadeq-studio', servers)
        self.assertIn('ElevenLabs', servers)
        self.assertEqual(servers['ElevenLabs']['url'], 'https://api.us.elevenlabs.io/v1/mcp')


if __name__ == '__main__':
    unittest.main()
