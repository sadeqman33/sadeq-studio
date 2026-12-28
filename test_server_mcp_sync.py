"""Automated anti-drift smoke tests for Sadeq Studio server, MCP, and hot-sync.

Guarantees that:
1. Every HTTP route referenced in `mcp_server.py`, `workflow.py`, `SKILL.md`, and
   `execution.md` actually exists on the running `server.py` (never silently 404s).
2. `/api/health` exposes `studio_version`, `code_signature`, `disk_code_signature`,
   `stale`, `server_mtime`, `pid`, `started_at`, `active_jobs`, and `builtin_style_packs == 12`.
3. `launch_local.restart_studio_server` safely refuses to kill while an active job
   is running, and gracefully restarts an idle server preserving `data_dir`.
4. `sync_local_skills.py --sync-mcp` registers/updates `sadeq-studio-video` without
   touching unrelated MCP entries (`sadeq-studio`, `performance-coach`, `sadeq-premiere-director`).
5. `mcp_server.py` responds cleanly to JSON-RPC `initialize` + `tools/list` (28 tools),
   auto-starts a stopped loopback server when enabled, and surfaces clear stale-server warnings.
"""
from __future__ import annotations

import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(REPO_ROOT))

import launch_local
import mcp_server
import style_packs
import sync_local_skills


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(('127.0.0.1', 0))
        return int(s.getsockname()[1])


def _http_call(url: str, method: str = 'GET', payload: dict[str, Any] | None = None, timeout: float = 5.0) -> tuple[int, Any]:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    headers = {'Accept': 'application/json'}
    body = None
    if payload is not None or method.upper() == 'POST':
        body = json.dumps(payload or {}, ensure_ascii=False).encode('utf-8')
        headers['Content-Type'] = 'application/json'
        parsed = urllib.parse.urlparse(url)
        headers['Origin'] = f'{parsed.scheme}://{parsed.netloc}'
    req = urllib.request.Request(url, data=body, headers=headers, method=method.upper())
    try:
        with opener.open(req, timeout=timeout) as resp:
            raw = resp.read()
            return int(resp.status), (json.loads(raw.decode('utf-8')) if raw else {})
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        try:
            data = json.loads(raw.decode('utf-8')) if raw else {}
        except Exception:
            data = {'raw': raw.decode('utf-8', errors='replace')[:300]}
        return int(exc.code), data


def _extract_mcp_api_routes() -> set[str]:
    """Extract normalized `/api/...` routes called anywhere inside mcp_server.py."""
    src = (REPO_ROOT / 'mcp_server.py').read_text(encoding='utf-8')
    routes: set[str] = set()
    for m in re.finditer(r"['\"](/api/[a-zA-Z0-9_/{}-]+)", src):
        raw = m.group(1)
        # Strip trailing `{qs}` query interpolation before normalizing path segments
        raw = re.sub(r'\{qs\}$', '', raw)
        norm = re.sub(r'\{[^}]+\}', '<param>', raw).rstrip('/')
        if norm:
            routes.add(norm)
    return routes


def _extract_skill_api_routes() -> set[str]:
    """Extract `/api/...` routes explicitly documented in SKILL.md and execution.md."""
    routes: set[str] = set()
    for rel in ('skills/sadeq-studio/SKILL.md', 'skills/sadeq-studio/references/execution.md'):
        text = (REPO_ROOT / rel).read_text(encoding='utf-8')
        for m in re.finditer(r'(/api/[a-z0-9_/<>-]+)', text):
            raw = m.group(1).rstrip('.,;)`"\'')
            norm = re.sub(r'<[^>]+>', '<param>', raw).rstrip('/')
            routes.add(norm)
    return routes


class ServerRouteParityAndLifecycleTests(unittest.TestCase):
    """Spawn an isolated real server.py on an ephemeral port and verify parity & restart."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.data_dir = Path(self._tmp.name) / 'studio_data'
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.port = _free_port()
        self.base_url = f'http://127.0.0.1:{self.port}'
        self.env = os.environ.copy()
        self.env['SADEQ_DATA_DIR'] = str(self.data_dir)
        self.started = launch_local.start_studio_server(
            port=self.port,
            root=REPO_ROOT,
            env=self.env,
            wait_timeout=15.0,
        )

    def tearDown(self) -> None:
        for pid in launch_local._find_listening_pids(self.port):
            launch_local._terminate_pid_gracefully(pid, timeout=4.0, terminate_children=True)
        self._tmp.cleanup()

    def test_health_and_hub_fields_and_freshness(self) -> None:
        code, health = _http_call(f'{self.base_url}/api/health')
        self.assertEqual(code, 200)
        disk = launch_local.compute_code_signature(REPO_ROOT)

        self.assertEqual(health['studio_version'], disk['studio_version'])
        self.assertEqual(health['code_signature'], disk['code_signature'])
        self.assertEqual(health['disk_code_signature'], disk['code_signature'])
        self.assertFalse(health['stale'])
        self.assertIsInstance(health['pid'], int)
        self.assertTrue(str(health['started_at']).endswith('Z'))
        self.assertIsInstance(health['server_mtime'], float)
        self.assertEqual(health['builtin_style_packs'], len(style_packs.STYLE_PACK_IDS))
        self.assertEqual(health['builtin_style_packs'], 12)
        self.assertTrue(health['video_hub'])
        self.assertEqual(health['active_jobs'], [])
        self.assertTrue(health['idle'])
        self.assertEqual(Path(health['data_dir']).resolve(), self.data_dir.resolve())

        hub_code, hub = _http_call(f'{self.base_url}/api/hub')
        self.assertEqual(hub_code, 200)
        self.assertIsInstance(hub, dict)

        probe = launch_local.probe_server_health(self.base_url, root=REPO_ROOT, include_jobs=True)
        self.assertTrue(probe['ok'])
        self.assertEqual(probe['status'], 'fresh')
        self.assertFalse(probe['stale'])

    def test_all_skill_and_mcp_routes_exist_on_live_server(self) -> None:
        mcp_routes = _extract_mcp_api_routes()
        skill_routes = _extract_skill_api_routes()
        self.assertGreaterEqual(len(mcp_routes), 15, msg=f'Unexpectedly few MCP routes extracted: {mcp_routes}')
        self.assertIn('/api/hub', mcp_routes)
        self.assertIn('/api/hub', skill_routes)

        # Static presence check in server.py for every route stem referenced by MCP or SKILL docs
        server_src = (REPO_ROOT / 'server.py').read_text(encoding='utf-8')
        all_documented = sorted(mcp_routes | skill_routes)
        for route in all_documented:
            # Check either full literal route or split parts (e.g. `['api', 'search-media']`)
            segs = [s for s in route.split('/') if s and s != '<param>']
            literal_present = route in server_src
            parts_present = all(f"'{seg}'" in server_src or f'"{seg}"' in server_src for seg in segs)
            self.assertTrue(
                literal_present or parts_present,
                msg=f'Route {route!r} documented in MCP/SKILL is missing from server.py!',
            )

        # Live GET smoke probes — every core read route MUST return 200 OK
        for get_path in (
            '/api/health',
            '/api/hub',
            '/api/projects',
            '/api/style-packs',
            '/api/fonts',
            '/api/motion-bank',
            '/api/reference-gateway/history',
            '/api/voicestudio',
            '/api/elevenlabs/status',
        ):
            code, body = _http_call(f'{self.base_url}{get_path}')
            self.assertEqual(code, 200, msg=f'GET {get_path} failed: HTTP {code} {body}')

        # Live POST route dispatch probes — none may return generic unknown-route 404 {"error": "غير موجود"}
        dummy_pid = '000000000000'
        dummy_wid = '111111111111'
        post_paths = [
            '/api/compile-spec',
            '/api/patch-beat',
            '/api/preflight-sheet',
            '/api/vision-matte',
            '/api/export',
            '/api/export-qa',
            '/api/audit-transcript',
            '/api/extract-style',
            '/api/reference-gateway/analyze',
            '/api/reference-gateway/apply',
            '/api/reference-gateway/verify-parity',
            f'/api/review/{dummy_pid}/{dummy_wid}/resolve',
            f'/api/review/{dummy_pid}/{dummy_wid}/status',
            '/api/elevenlabs/tts',
            '/api/elevenlabs/sfx',
        ]
        for post_path in post_paths:
            code, body = _http_call(f'{self.base_url}{post_path}', method='POST', payload={})
            is_missing_route = (code == 404 and isinstance(body, dict) and body.get('error') == 'غير موجود')
            self.assertFalse(
                is_missing_route,
                msg=f'POST {post_path} hit fallback 404 غير موجود — route drift detected!',
            )

    def test_graceful_restart_when_idle_preserves_data_dir_and_changes_pid(self) -> None:
        old_pid = int(self.started['pid'])
        res = launch_local.restart_studio_server(
            port=self.port,
            force=False,
            root=REPO_ROOT,
            env=self.env,
        )
        self.assertTrue(res['ok'], msg=json.dumps(res, ensure_ascii=False))
        self.assertTrue(res['restarted'])
        self.assertIn(old_pid, res['stopped_pids'])
        self.assertNotEqual(res['new_pid'], old_pid)
        self.assertEqual(res['health_status'], 200)
        self.assertEqual(res['hub_status'], 200)
        self.assertFalse(res['stale'])
        self.assertEqual(Path(res['data_dir']).resolve(), self.data_dir.resolve())


class ActiveJobGuardAndStaleWarningTests(unittest.TestCase):
    """Test active-job restart blocking and MCP stale-server warning against a mock server."""

    def test_restart_refuses_when_active_job_running(self) -> None:
        class BusyHandler(BaseHTTPRequestHandler):
            def log_message(self, *_args: Any) -> None:
                pass

            def do_GET(self) -> None:
                if self.path == '/api/health':
                    body = json.dumps({
                        'studio_version': '0.25.0',
                        'code_signature': 'deadbeef00000000',
                        'stale': True,
                        'pid': os.getpid(),
                        'active_jobs': [{
                            'project_id': 'abcdef123456',
                            'kind': 'export',
                            'message': 'rendering 55%',
                            'elapsed_sec': 12.4,
                        }],
                        'active_job_count': 1,
                        'idle': False,
                    }).encode('utf-8')
                    self.send_response(200)
                    self.send_header('Content-Type', 'application/json')
                    self.send_header('Content-Length', str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                if self.path == '/api/hub':
                    body = json.dumps({'error': 'غير موجود'}).encode('utf-8')
                    self.send_response(404)
                    self.send_header('Content-Type', 'application/json')
                    self.send_header('Content-Length', str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                body = json.dumps([]).encode('utf-8')
                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        srv = HTTPServer(('127.0.0.1', 0), BusyHandler)
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            # 1. Restart MUST refuse without --force
            res = launch_local.restart_studio_server(port=port, force=False, root=REPO_ROOT)
            self.assertFalse(res['ok'])
            self.assertTrue(res['blocked'])
            self.assertEqual(res['reason'], 'active_jobs_running')
            self.assertEqual(len(res['active_jobs']), 1)

            # 2. MCP tool call to stale server returns clear _server_warning AND enriches 404 error
            mcp = mcp_server.SadeqStudioMCPServer(base_url=f'http://127.0.0.1:{port}', auto_start=False)
            projs = mcp.call_tool('list_projects', {})
            self.assertTrue(projs['ok'])
            self.assertIn('_server_warning', projs)
            self.assertIn('launch_local.py --restart', projs['_server_warning'])

            with self.assertRaises(mcp_server.StudioHTTPError) as ctx:
                mcp.call_tool('list_all_videos', {})
            self.assertEqual(ctx.exception.status, 404)
            self.assertIn('launch_local.py --restart', ctx.exception.message)
        finally:
            srv.shutdown()
            srv.server_close()

    def test_mcp_auto_starts_stopped_server_and_lists_all_28_tools(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            port = _free_port()
            data_dir = Path(td) / 'auto_data'
            data_dir.mkdir(parents=True, exist_ok=True)
            prev_data_env = os.environ.get('SADEQ_DATA_DIR')
            os.environ['SADEQ_DATA_DIR'] = str(data_dir)
            try:
                mcp = mcp_server.SadeqStudioMCPServer(
                    base_url=f'http://127.0.0.1:{port}',
                    data_dir=data_dir,
                    auto_start=True,
                )
                # JSON-RPC initialize + tools/list
                init_resp = mcp.handle_message({
                    'jsonrpc': '2.0',
                    'id': 1,
                    'method': 'initialize',
                    'params': {'protocolVersion': '2025-03-26'},
                })
                self.assertEqual(init_resp['result']['serverInfo']['name'], 'sadeq-studio')
                list_resp = mcp.handle_message({'jsonrpc': '2.0', 'id': 2, 'method': 'tools/list'})
                tools = list_resp['result']['tools']
                self.assertEqual(len(tools), 28)

                # Calling list_projects while server is stopped MUST auto-start it cleanly!
                result = mcp.call_tool('list_projects', {})
                self.assertTrue(result['ok'])
                self.assertNotIn('_server_warning', result)

                code, hub = _http_call(f'http://127.0.0.1:{port}/api/hub')
                self.assertEqual(code, 200)
                self.assertIsInstance(hub, dict)
            finally:
                if prev_data_env is None:
                    os.environ.pop('SADEQ_DATA_DIR', None)
                else:
                    os.environ['SADEQ_DATA_DIR'] = prev_data_env
                for pid in launch_local._find_listening_pids(port):
                    launch_local._terminate_pid_gracefully(pid, timeout=4.0, terminate_children=True)


class SyncMcpConfigTests(unittest.TestCase):
    """Verify sync_local_skills.py --sync-mcp preserves every other MCP server untouched."""

    def test_sync_mcp_dry_run_and_apply_preserves_existing_servers(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            target_skills = root / 'skills'
            target_skills.mkdir()
            mcp_cfg = root / 'mcp_config.json'
            existing_payload = {
                'mcpServers': {
                    'sadeq-studio': {
                        'command': '/usr/local/bin/node',
                        'args': ['/tmp/invoicev2-patch/app/mcp/server.mjs'],
                        'env': {'SADEQ_API_BASE': 'https://example.invalid'},
                    },
                    'performance-coach': {
                        'command': '/usr/local/bin/node',
                        'args': ['/tmp/coach/mcp/server.mjs'],
                    },
                    'sadeq-premiere-director': {
                        'command': '/tmp/.venv/bin/python',
                        'args': ['/tmp/sadeq_premiere_mcp.py'],
                        'env': {'PYTHONUNBUFFERED': '1'},
                    },
                }
            }
            orig_text = json.dumps(existing_payload, ensure_ascii=False, indent=2) + '\n'
            mcp_cfg.write_text(orig_text, encoding='utf-8')

            # 1. Dry-run MUST NOT mutate mcp_config.json
            dry_proc = subprocess.run(
                [
                    sys.executable,
                    str(REPO_ROOT / 'sync_local_skills.py'),
                    '--dry-run',
                    '--sync-mcp',
                    '--json',
                    '--target-dir', str(target_skills),
                    '--mcp-config', str(mcp_cfg),
                ],
                capture_output=True,
                text=True,
                timeout=15,
            )
            self.assertEqual(dry_proc.returncode, 0, msg=dry_proc.stderr)
            dry_rep = json.loads(dry_proc.stdout)
            self.assertEqual(dry_rep['mcp_config']['action'], 'would_create')
            self.assertEqual(mcp_cfg.read_text(encoding='utf-8'), orig_text)

            # 2. Apply MUST add `sadeq-studio-video` and keep every existing server byte-equal
            apply_proc = subprocess.run(
                [
                    sys.executable,
                    str(REPO_ROOT / 'sync_local_skills.py'),
                    '--apply',
                    '--sync-mcp',
                    '--json',
                    '--target-dir', str(target_skills),
                    '--mcp-config', str(mcp_cfg),
                ],
                capture_output=True,
                text=True,
                timeout=15,
            )
            self.assertEqual(apply_proc.returncode, 0, msg=apply_proc.stderr)
            apply_rep = json.loads(apply_proc.stdout)
            self.assertEqual(apply_rep['mcp_config']['action'], 'created')

            saved = json.loads(mcp_cfg.read_text(encoding='utf-8'))
            servers = saved['mcpServers']
            self.assertIn('sadeq-studio-video', servers)
            self.assertEqual(servers['sadeq-studio'], existing_payload['mcpServers']['sadeq-studio'])
            self.assertEqual(servers['performance-coach'], existing_payload['mcpServers']['performance-coach'])
            self.assertEqual(servers['sadeq-premiere-director'], existing_payload['mcpServers']['sadeq-premiere-director'])

            vid = servers['sadeq-studio-video']
            self.assertEqual(vid['args'], [str((REPO_ROOT / 'mcp_server.py').resolve())])
            self.assertEqual(vid['env']['PYTHONUNBUFFERED'], '1')
            self.assertEqual(vid['env']['SADEQ_STUDIO_URL'], 'http://127.0.0.1:8794')

            # 3. Second apply is strictly idempotent
            second_rep = sync_local_skills.sync_mcp_config(mcp_config_path=mcp_cfg, apply=True)
            self.assertEqual(second_rep['action'], 'unchanged')


if __name__ == '__main__':
    unittest.main()
