"""Launch, inspect, and safely restart the local Sadeq Studio server.

Preserves `~/.config/sadeq-studio/runtime.json["data_dir"]` and live projects,
detects in-memory stale servers against backend files on disk, and refuses to
interrupt running render/export jobs unless `--force` is explicitly passed.
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import os
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
DEFAULT_PORT = 8794
DEFAULT_URL = f'http://127.0.0.1:{DEFAULT_PORT}'

WATCHED_BACKEND_FILES: tuple[str, ...] = (
    'server.py',
    'mcp_server.py',
    'workflow.py',
    'launch_local.py',
    'style_packs.py',
    'style_compiler.py',
    'export_qa.py',
    'audio_forensics.py',
    'sound_design_engine.py',
    'reference_gateway.py',
    'motion_parity.py',
    'motion_math.py',
    'video_hub.py',
    'review_notes.py',
    'hybrid_renderer.py',
    'elevenlabs_bridge.py',
    'studio_taste_memory.py',
    'pro_matting_engine.py',
    'voice_purifier.py',
    'music_intelligence.py',
    'motion_smoothness_trainer.py',
    'visual_trick_trainer.py',
    'scene_inspector.py',
    'style_curator.py',
    'premiere_bridge.py',
    'glb_foundry.py',
    'vfx_tracker_speedramp.py',
    'iraqi_asr_prosody.py',
    'retention_growth_loop.py',
    'turbo_templates.py',
    'turbo_scheduler.py',
    'ae_motion_kit.js',
    'studio_textures.js',
    'studio_tricks_kit.js',
    'studio_glb_loader.mjs',
    'render_shutter_3d.mjs',
    'plugin.json',
)


def _no_proxy_opener() -> urllib.request.OpenerDirector:
    return urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _load_runtime_config(config_path: str | Path | None = None) -> dict[str, Any]:
    config = Path(config_path) if config_path is not None else (Path.home() / '.config/sadeq-studio/runtime.json')
    if not config.is_file():
        return {}
    try:
        raw = json.loads(config.read_text(encoding='utf-8'))
        return raw if isinstance(raw, dict) else {}
    except (OSError, ValueError, TypeError):
        return {}


def resolve_data_dir(env: dict[str, str] | None = None, config_path: str | Path | None = None, root: str | Path | None = None) -> Path:
    cur_env = os.environ if env is None else env
    base_root = ROOT if root is None else Path(root)
    if cur_env.get('SADEQ_DATA_DIR'):
        return Path(cur_env['SADEQ_DATA_DIR']).expanduser()
    cfg = _load_runtime_config(config_path)
    cfg_data = cfg.get('data_dir')
    if isinstance(cfg_data, str) and cfg_data.strip():
        return Path(cfg_data.strip()).expanduser()
    cfg_root = cfg.get('runtime_root')
    if isinstance(cfg_root, str) and cfg_root.strip():
        original = Path(cfg_root.strip()).expanduser()
        if (original / 'data').is_dir():
            return original / 'data'
    return base_root / 'data'


def settings(env: dict[str, str] | None = None, config_path: str | Path | None = None, root: str | Path | None = None) -> dict[str, str]:
    out_env = os.environ.copy() if env is None else dict(env)
    base_root = ROOT if root is None else Path(root)
    cfg = _load_runtime_config(config_path)
    cfg_root = cfg.get('runtime_root')
    original = Path(cfg_root.strip()).expanduser() if isinstance(cfg_root, str) and cfg_root.strip() else None
    if not out_env.get('SADEQ_DATA_DIR'):
        out_env['SADEQ_DATA_DIR'] = str(resolve_data_dir(env=out_env, config_path=config_path, root=base_root))
    for key, relative in [
        ('SADEQ_ASR_PYTHON', '.venv-asr/bin/python'),
        ('SADEQ_CUTOUT_PYTHON', '.venv-cutout/bin/python'),
        ('SADEQ_CUTOUT_MODEL', 'models/selfie_segmenter.tflite'),
    ]:
        if out_env.get(key):
            continue
        for base in [base_root, original]:
            if base and (base / relative).exists():
                out_env[key] = str(base / relative)
                break
    return out_env


def compute_code_signature(
    root: str | Path | None = None,
    files: tuple[str, ...] = WATCHED_BACKEND_FILES,
) -> dict[str, Any]:
    """Compute a fast, deterministic SHA-256 signature of backend code files on disk."""
    base = Path(root).expanduser().resolve() if root is not None else ROOT
    h = hashlib.sha256()
    watched = 0
    latest_mtime = 0.0
    server_mtime = 0.0
    for rel in files:
        p = base / rel
        if not p.is_file():
            continue
        watched += 1
        try:
            st = p.stat()
            raw = p.read_bytes()
        except OSError:
            continue
        mtime = float(st.st_mtime)
        if mtime > latest_mtime:
            latest_mtime = mtime
        if rel == 'server.py':
            server_mtime = mtime
        h.update(rel.encode('utf-8'))
        h.update(b'\0')
        h.update(hashlib.sha256(raw).digest())
        h.update(b'\n')

    studio_version = 'unknown'
    plugin_file = base / 'plugin.json'
    if plugin_file.is_file():
        try:
            studio_version = str(json.loads(plugin_file.read_text(encoding='utf-8')).get('version') or 'unknown')
        except Exception:
            pass

    return {
        'code_signature': h.hexdigest()[:16],
        'studio_version': studio_version,
        'server_mtime': round(server_mtime, 3),
        'latest_mtime': round(latest_mtime, 3),
        'watched_files': watched,
        'runtime_root': str(base),
    }


def _http_get_json(url: str, timeout: float = 3.0) -> tuple[int, Any]:
    req = urllib.request.Request(url, headers={'Accept': 'application/json'})
    try:
        with _no_proxy_opener().open(req, timeout=timeout) as resp:
            raw = resp.read()
            return int(resp.status), (json.loads(raw.decode('utf-8')) if raw else {})
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        try:
            payload = json.loads(raw.decode('utf-8')) if raw else {}
        except Exception:
            payload = {'error': raw.decode('utf-8', errors='replace')[:300]}
        return int(exc.code), payload


def find_active_jobs(
    base_url: str = DEFAULT_URL,
    *,
    health: dict[str, Any] | None = None,
    timeout: float = 3.0,
) -> list[dict[str, Any]]:
    """Return active running jobs on the live Studio server (supports both new & legacy servers)."""
    if isinstance(health, dict) and isinstance(health.get('active_jobs'), list):
        return [j for j in health['active_jobs'] if isinstance(j, dict)]

    # Legacy server fallback: scan /api/projects and /api/status/<pid>
    url = base_url.rstrip('/')
    active: list[dict[str, Any]] = []
    try:
        code, projects = _http_get_json(f'{url}/api/projects', timeout=timeout)
    except Exception:
        return active
    if code != 200 or not isinstance(projects, list):
        return active
    now = time.time()
    for p in projects:
        if not isinstance(p, dict) or not p.get('id'):
            continue
        pid = str(p['id'])
        try:
            sc, st = _http_get_json(f'{url}/api/status/{pid}', timeout=timeout)
        except Exception:
            continue
        if sc != 200 or not isinstance(st, dict):
            continue
        job = st.get('job') if isinstance(st.get('job'), dict) else {}
        if st.get('running') or job.get('running'):
            started = job.get('started')
            elapsed = round(max(0.0, now - float(started)), 1) if isinstance(started, (int, float)) else None
            active.append({
                'project_id': pid,
                'project_name': p.get('name', ''),
                'kind': job.get('kind', 'unknown'),
                'message': job.get('message', ''),
                'started': started,
                'elapsed_sec': elapsed,
                'progress': job.get('progress'),
                'export_version': job.get('export_version'),
            })
    return active


def probe_server_health(
    base_url: str = DEFAULT_URL,
    *,
    root: str | Path | None = None,
    timeout: float = 3.0,
    include_jobs: bool = False,
) -> dict[str, Any]:
    """Inspect live Studio server health and detect whether in-memory code is stale vs disk."""
    url = base_url.rstrip('/')
    disk = compute_code_signature(root)
    try:
        code, health = _http_get_json(f'{url}/api/health', timeout=timeout)
    except (OSError, ValueError) as exc:
        return {
            'ok': False,
            'status': 'stopped',
            'running': False,
            'stale': False,
            'url': url,
            'error': str(exc),
            'disk': disk,
            'health': None,
            'active_jobs': [],
            'stale_reasons': [],
        }

    if code != 200 or not isinstance(health, dict) or not health.get('studio_version'):
        return {
            'ok': False,
            'status': 'unhealthy',
            'running': False,
            'stale': False,
            'url': url,
            'http_status': code,
            'disk': disk,
            'health': health if isinstance(health, dict) else None,
            'active_jobs': [],
            'stale_reasons': [f'/api/health returned HTTP {code}'],
        }

    reasons: list[str] = []
    mem_sig = health.get('code_signature')
    mem_ver = str(health.get('studio_version') or '')
    mem_mtime = health.get('server_mtime')

    if not mem_sig:
        reasons.append('running_server_missing_code_signature_legacy_build')
    elif mem_sig != disk['code_signature']:
        reasons.append(f"code_signature_mismatch (running={mem_sig}, disk={disk['code_signature']})")

    if health.get('stale') is True and 'server_self_reported_stale' not in reasons:
        reasons.append('server_self_reported_stale')

    if disk['studio_version'] != 'unknown' and mem_ver and mem_ver != disk['studio_version']:
        reasons.append(f"studio_version_mismatch (running={mem_ver}, disk={disk['studio_version']})")

    if isinstance(mem_mtime, (int, float)) and disk['server_mtime'] and (disk['server_mtime'] - float(mem_mtime)) > 0.5:
        reasons.append(f"server_py_newer_on_disk (running_mtime={mem_mtime}, disk_mtime={disk['server_mtime']})")

    stale = bool(reasons)
    active_jobs = find_active_jobs(url, health=health, timeout=timeout) if include_jobs else (
        health.get('active_jobs', []) if isinstance(health.get('active_jobs'), list) else []
    )
    warning_ar = ''
    if stale:
        pid_note = f" (PID {health['pid']})" if health.get('pid') else ''
        warning_ar = (
            f'تحذير: السيرفر الشغّال على {url}{pid_note} يعمل على نسخة قديمة بالذاكرة أقدم من الكود على القرص '
            f'({"; ".join(reasons)}). شغّل `python3 launch_local.py --restart` أو `python3 workflow.py restart-server` لتحديثه بأمان.'
        )

    return {
        'ok': not stale,
        'status': 'stale' if stale else 'fresh',
        'running': True,
        'stale': stale,
        'url': url,
        'http_status': code,
        'pid': health.get('pid'),
        'started_at': health.get('started_at'),
        'studio_version': mem_ver,
        'code_signature': mem_sig,
        'disk': disk,
        'health': health,
        'active_jobs': active_jobs,
        'stale_reasons': reasons,
        'warning_ar': warning_ar,
    }


def _find_listening_pids(port: int) -> list[int]:
    """Return PIDs listening on TCP `port` (macOS/Linux lsof)."""
    try:
        res = subprocess.run(
            ['lsof', '-nP', f'-iTCP:{int(port)}', '-sTCP:LISTEN', '-t'],
            capture_output=True,
            text=True,
            timeout=5.0,
            check=False,
        )
    except OSError:
        return []
    pids: list[int] = []
    for tok in res.stdout.split():
        if tok.isdigit():
            pid = int(tok)
            if pid not in pids:
                pids.append(pid)
    return pids


def _pid_command(pid: int) -> str:
    try:
        res = subprocess.run(
            ['ps', '-p', str(int(pid)), '-o', 'command='],
            capture_output=True,
            text=True,
            timeout=5.0,
            check=False,
        )
        return res.stdout.strip()
    except OSError:
        return ''


def _child_pids(pid: int) -> list[int]:
    try:
        res = subprocess.run(
            ['pgrep', '-P', str(int(pid))],
            capture_output=True,
            text=True,
            timeout=5.0,
            check=False,
        )
    except OSError:
        return []
    return [int(x) for x in res.stdout.split() if x.isdigit()]


def _is_studio_server_command(cmd: str, root: Path | None = None) -> bool:
    if not cmd:
        return False
    low = cmd.lower()
    if 'server.py' not in low:
        return False
    if root is not None:
        base_str = str(root.resolve()).lower()
        if base_str in low:
            return True
    # Also accept `python ... server.py --port ...` if verified via /api/health
    return 'python' in low and 'server.py' in low


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(int(pid), 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def _terminate_pid_gracefully(pid: int, *, timeout: float = 6.0, terminate_children: bool = False) -> bool:
    """Send SIGTERM (and SIGKILL only after timeout) to a verified Sadeq Studio server PID."""
    if not _pid_alive(pid):
        return True
    children = _child_pids(pid) if terminate_children else []
    try:
        os.kill(pid, signal.SIGTERM)
    except ProcessLookupError:
        return True
    if terminate_children:
        for cpid in children:
            try:
                os.kill(cpid, signal.SIGTERM)
            except OSError:
                pass

    deadline = time.monotonic() + max(0.5, float(timeout))
    while time.monotonic() < deadline:
        if not _pid_alive(pid):
            break
        time.sleep(0.1)

    if _pid_alive(pid):
        try:
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        time.sleep(0.2)

    if terminate_children:
        for cpid in children:
            if _pid_alive(cpid):
                try:
                    os.kill(cpid, signal.SIGKILL)
                except OSError:
                    pass
    return not _pid_alive(pid)


def start_studio_server(
    *,
    port: int = DEFAULT_PORT,
    root: str | Path | None = None,
    env: dict[str, str] | None = None,
    config_path: str | Path | None = None,
    wait_timeout: float = 12.0,
) -> dict[str, Any]:
    """Start `server.py --port <port>` cleanly in background and verify /api/health + /api/hub."""
    base_root = Path(root).expanduser().resolve() if root is not None else ROOT
    run_env = settings(env=env, config_path=config_path, root=base_root)
    run_env['PYTHONUNBUFFERED'] = '1'
    data_dir = Path(run_env['SADEQ_DATA_DIR']).expanduser()
    log_dir = data_dir / '.logs'
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / f'server-{int(port)}.log'

    server_script = base_root / 'server.py'
    if not server_script.is_file():
        raise FileNotFoundError(f'server.py not found at {server_script}')

    with log_path.open('ab') as log_fh:
        stamp = datetime.datetime.now(datetime.timezone.utc).isoformat().replace('+00:00', 'Z')
        log_fh.write(f'\n--- Sadeq Studio server start ({stamp}) port={port} data_dir={data_dir} ---\n'.encode('utf-8'))
        log_fh.flush()
        proc = subprocess.Popen(
            [sys.executable, str(server_script), '--port', str(int(port))],
            cwd=str(base_root),
            env=run_env,
            stdin=subprocess.DEVNULL,
            stdout=log_fh,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )

    url = f'http://127.0.0.1:{int(port)}'
    deadline = time.monotonic() + max(1.0, float(wait_timeout))
    last_err = ''
    health_code = 0
    health_body: Any = None
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise RuntimeError(
                f'server.py exited immediately with code {proc.returncode}; inspect {log_path}'
            )
        try:
            health_code, health_body = _http_get_json(f'{url}/api/health', timeout=2.0)
            if health_code == 200 and isinstance(health_body, dict) and health_body.get('studio_version'):
                break
        except Exception as exc:
            last_err = str(exc)
        time.sleep(0.15)
    else:
        raise RuntimeError(f'Timed out waiting for {url}/api/health ({last_err}); inspect {log_path}')

    hub_code = 0
    hub_ok = False
    try:
        hub_code, hub_body = _http_get_json(f'{url}/api/hub', timeout=3.0)
        hub_ok = hub_code == 200 and isinstance(hub_body, dict)
    except Exception as exc:
        hub_body = {'error': str(exc)}

    # Intentionally detached daemon: suppress spurious Python ResourceWarning on Popen GC
    proc._child_created = False  # type: ignore[attr-defined]

    return {
        'ok': health_code == 200 and hub_ok,
        'url': url,
        'pid': health_body.get('pid') or proc.pid,
        'studio_version': health_body.get('studio_version'),
        'code_signature': health_body.get('code_signature'),
        'stale': bool(health_body.get('stale', False)),
        'builtin_style_packs': health_body.get('builtin_style_packs'),
        'style_packs': health_body.get('style_packs'),
        'data_dir': str(data_dir),
        'log_path': str(log_path),
        'health_status': health_code,
        'hub_status': hub_code,
        'health': health_body,
    }


def ensure_studio_running(
    base_url: str = DEFAULT_URL,
    *,
    root: str | Path | None = None,
    env: dict[str, str] | None = None,
    config_path: str | Path | None = None,
    auto_start: bool = True,
    wait_timeout: float = 10.0,
) -> dict[str, Any]:
    """Ensure local Studio server is reachable; auto-start when stopped, report if stale."""
    parsed = urllib.parse.urlparse(base_url)
    port = parsed.port or DEFAULT_PORT
    probe = probe_server_health(base_url, root=root, timeout=2.5, include_jobs=False)
    if probe['running']:
        probe['auto_started'] = False
        return probe
    if not auto_start:
        probe['auto_started'] = False
        return probe
    started = start_studio_server(
        port=port,
        root=root,
        env=env,
        config_path=config_path,
        wait_timeout=wait_timeout,
    )
    after = probe_server_health(base_url, root=root, timeout=3.0, include_jobs=False)
    after['auto_started'] = True
    after['start_result'] = started
    return after


def restart_studio_server(
    *,
    port: int = DEFAULT_PORT,
    force: bool = False,
    root: str | Path | None = None,
    env: dict[str, str] | None = None,
    config_path: str | Path | None = None,
    stop_timeout: float = 6.0,
    start_timeout: float = 12.0,
) -> dict[str, Any]:
    """Safely restart local Sadeq Studio server on `port` without interrupting running jobs."""
    base_root = Path(root).expanduser().resolve() if root is not None else ROOT
    url = f'http://127.0.0.1:{int(port)}'
    before = probe_server_health(url, root=base_root, timeout=3.0, include_jobs=True)
    active_jobs = before.get('active_jobs') or []

    if before['running'] and active_jobs and not force:
        return {
            'ok': False,
            'blocked': True,
            'reason': 'active_jobs_running',
            'url': url,
            'active_jobs': active_jobs,
            'message_ar': (
                f'تم رفض إعادة التشغيل لحماية {len(active_jobs)} عملية شغّالة حالياً على المنفذ {port}. '
                'انتظر انتهاء الرندر/التصدير أو مرّر `--force` فقط إذا تأكدت إن العملية معلّقة.'
            ),
            'before': before,
        }

    stopped_pids: list[int] = []
    candidate_pids: list[int] = []
    if isinstance(before.get('pid'), int):
        candidate_pids.append(int(before['pid']))
    for lpid in _find_listening_pids(port):
        if lpid not in candidate_pids:
            candidate_pids.append(lpid)

    for pid in candidate_pids:
        if pid == os.getpid():
            continue
        cmd = _pid_command(pid)
        verified_studio = _is_studio_server_command(cmd, root=base_root) or (
            before['running'] and isinstance(before.get('pid'), int) and pid == int(before['pid'])
        )
        if not verified_studio:
            return {
                'ok': False,
                'blocked': True,
                'reason': 'port_owned_by_unrelated_process',
                'url': url,
                'pid': pid,
                'command': cmd,
                'message_ar': f'المنفذ {port} مستخدم بواسطة عملية غير تابعة لـ Sadeq Studio (PID {pid}): {cmd}',
            }
        _terminate_pid_gracefully(pid, timeout=stop_timeout, terminate_children=bool(force))
        stopped_pids.append(pid)

    # Wait until port is fully released before launching replacement
    if stopped_pids:
        deadline = time.monotonic() + max(1.0, float(stop_timeout))
        while time.monotonic() < deadline:
            if not _find_listening_pids(port):
                break
            time.sleep(0.1)

    started = start_studio_server(
        port=port,
        root=base_root,
        env=env,
        config_path=config_path,
        wait_timeout=start_timeout,
    )
    after = probe_server_health(url, root=base_root, timeout=3.0, include_jobs=True)
    return {
        'ok': bool(started.get('ok')) and not bool(after.get('stale')),
        'restarted': True,
        'forced': bool(force),
        'url': url,
        'stopped_pids': stopped_pids,
        'previous_active_jobs_bypassed': active_jobs if force else [],
        'new_pid': started.get('pid'),
        'studio_version': started.get('studio_version'),
        'code_signature': started.get('code_signature'),
        'builtin_style_packs': started.get('builtin_style_packs'),
        'style_packs': started.get('style_packs'),
        'health_status': started.get('health_status'),
        'hub_status': started.get('hub_status'),
        'stale': bool(after.get('stale', False)),
        'data_dir': started.get('data_dir'),
        'log_path': started.get('log_path'),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description='Launch, inspect, or safely restart local Sadeq Studio.')
    ap.add_argument('--check', action='store_true', help='Print local environment readiness JSON.')
    ap.add_argument('--health', action='store_true', help='Inspect live server health and staleness against disk.')
    ap.add_argument('--restart', action='store_true', help='Gracefully restart local server if no active job is running.')
    ap.add_argument('--force', action='store_true', help='Allow --restart even if a stuck/running job is reported.')
    ap.add_argument('--port', type=int, default=DEFAULT_PORT, help=f'Local loopback port (default: {DEFAULT_PORT}).')
    ap.add_argument('--no-browser', action='store_true', help='Do not open browser window automatically.')
    ap.add_argument('--json', action='store_true', help='Print structured JSON output.')
    args = ap.parse_args(argv)
    env = settings()

    if args.check:
        print(json.dumps({
            'app': 'Sadeq Studio',
            'root': str(ROOT),
            'data_dir': env['SADEQ_DATA_DIR'],
            'data_exists': Path(env['SADEQ_DATA_DIR']).is_dir(),
            'asr': Path(env.get('SADEQ_ASR_PYTHON', '/missing')).exists(),
            'cutout': Path(env.get('SADEQ_CUTOUT_PYTHON', '/missing')).exists(),
            'node_modules': (ROOT / 'node_modules').is_dir(),
            'disk_code': compute_code_signature(ROOT),
        }, ensure_ascii=False, indent=2))
        return 0

    url = f'http://127.0.0.1:{int(args.port)}'
    if args.health:
        report = probe_server_health(url, root=ROOT, include_jobs=True)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if report.get('ok') else 1

    if args.restart:
        report = restart_studio_server(port=args.port, force=bool(args.force), root=ROOT, env=env)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        if report.get('blocked'):
            return 2
        return 0 if report.get('ok') else 1

    probe = probe_server_health(url, root=ROOT, include_jobs=False)
    if probe['running']:
        if probe['stale']:
            print(probe['warning_ar'], file=sys.stderr, flush=True)
        if not args.no_browser and not env.get('SADEQ_NO_BROWSER'):
            subprocess.run(['open', url + '/'], check=False)
        return 0

    print(f'Sadeq Studio · {url}/', flush=True)
    process = subprocess.Popen([sys.executable, str(ROOT / 'server.py'), '--port', str(int(args.port))], cwd=ROOT, env=env)
    try:
        if not args.no_browser and not env.get('SADEQ_NO_BROWSER'):
            subprocess.run(['open', url + '/'], check=False)
        return int(process.wait())
    except KeyboardInterrupt:
        process.terminate()
        process.wait()
        return 0


if __name__ == '__main__':
    raise SystemExit(main())
